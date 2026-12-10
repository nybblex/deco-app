import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { isApiError, UI_ERROR_CODES, type Me } from "@/api/client";
import { acceptInvitation, invitationQuery, logout, meKey, meQuery } from "@/api/queries";
import { AuthLayout } from "@/components/AuthLayout";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { NewPasswordFields } from "@/components/NewPasswordFields";
import { newPasswordError } from "@/lib/password";
import { Button } from "@/components/ui/button";
import { setLocale } from "@/i18n";

/**
 * /console/invite/$token
 * - Sin contraseña todavía: pide nombre (opcional) y contraseña con confirmación.
 * - Con contraseña: hay que iniciar sesión como ESE usuario y después aceptar.
 * Al aceptar, entra al negocio.
 */
export function InvitePage() {
  const { t } = useTranslation();
  const { token } = useParams({ from: "/invite/$token" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const invitation = useQuery(invitationQuery(token));
  const me = useQuery(meQuery);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const accept = useMutation({
    mutationFn: (body: { name?: string; password?: string }) => acceptInvitation(token, body),
    onSuccess: async (data: Me) => {
      queryClient.setQueryData(meKey, data);
      setLocale(data.user.locale);
      const slug = invitation.data?.tenant.slug;
      await navigate(slug ? { to: "/$slug", params: { slug } } : { to: "/" });
    },
  });
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: () => queryClient.setQueryData(meKey, null),
  });

  if (invitation.isPending || me.isPending) {
    return (
      <AuthLayout title={t("invite.title")}>
        <Loading />
      </AuthLayout>
    );
  }
  if (invitation.isError) {
    const invalid = isApiError(invitation.error, UI_ERROR_CODES.invitationInvalid);
    return (
      <AuthLayout title={t("invite.invalid_title")}>
        {invalid ? (
          <p className="text-muted-foreground">{t("invite.invalid")}</p>
        ) : (
          <ErrorMessage error={invitation.error} />
        )}
        <Button asChild variant="link" className="mt-4">
          <Link to="/login">{t("invite.go_login")}</Link>
        </Button>
      </AuthLayout>
    );
  }

  const inv = invitation.data;
  const role = t(`roles.${inv.role}`);
  const summary = (
    <dl className="mb-5 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-md bg-muted p-3 text-sm">
      <dt className="text-muted-foreground">{t("invite.business")}</dt>
      <dd className="font-medium">{inv.tenant.name}</dd>
      <dt className="text-muted-foreground">{t("invite.role")}</dt>
      <dd className="font-medium">{role}</dd>
      <dt className="text-muted-foreground">{t("invite.email")}</dt>
      <dd className="font-medium break-all">{inv.email}</dd>
    </dl>
  );

  if (inv.needs_password) {
    const onSubmit = (e: FormEvent) => {
      e.preventDefault();
      const error = newPasswordError(password, confirm);
      setFormError(error);
      if (!error) accept.mutate({ password, ...(name.trim() ? { name: name.trim() } : {}) });
    };
    return (
      <AuthLayout
        title={t("invite.title")}
        description={t("invite.description", { tenant: inv.tenant.name, role })}
      >
        {summary}
        <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <Field
            label={t("invite.name")}
            hint={t("invite.name_hint")}
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <NewPasswordFields
            password={password}
            confirm={confirm}
            onPassword={setPassword}
            onConfirm={setConfirm}
            error={formError}
          />
          <ErrorMessage error={accept.error} />
          <Button type="submit" disabled={accept.isPending}>
            {t("invite.accept")}
          </Button>
        </form>
      </AuthLayout>
    );
  }

  const session = me.data;
  const sameUser = session?.user.email.toLowerCase() === inv.email.toLowerCase();
  return (
    <AuthLayout
      title={t("invite.title")}
      description={t("invite.description", { tenant: inv.tenant.name, role })}
    >
      {summary}
      {sameUser ? (
        <div className="flex flex-col gap-4">
          <ErrorMessage error={accept.error} />
          <Button onClick={() => accept.mutate({})} disabled={accept.isPending}>
            {t("invite.accept")}
          </Button>
        </div>
      ) : session ? (
        <div className="flex flex-col gap-4">
          <p className="text-sm">
            {t("invite.other_session", { current: session.user.email, email: inv.email })}
          </p>
          <ErrorMessage error={signOut.error} />
          <Button variant="outline" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
            {t("invite.switch_account")}
          </Button>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <p className="text-sm">{t("invite.login_first", { email: inv.email })}</p>
          <Button asChild>
            <Link to="/login" search={{ redirect: `/invite/${token}`, email: inv.email }}>
              {t("invite.login")}
            </Link>
          </Button>
        </div>
      )}
    </AuthLayout>
  );
}
