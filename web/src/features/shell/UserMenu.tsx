import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ChevronDown, KeyRound, LogOut } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { logout, meKey, updateMe } from "@/api/queries";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ChangePasswordDialog } from "@/features/auth/ChangePasswordDialog";
import { useMe } from "@/features/session/useMe";
import { SUPPORTED_LOCALES, setLocale } from "@/i18n";

/** Nombre, rol en el negocio actual (y "vía rol de plataforma"), idioma, contraseña y salir. */
export function UserMenu({ role, viaPlatformRole }: { role?: string; viaPlatformRole?: boolean }) {
  const { t, i18n } = useTranslation();
  const me = useMe();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [passwordOpen, setPasswordOpen] = useState(false);

  const language = useMutation({
    mutationFn: (locale: string) => updateMe({ locale }),
    onMutate: (locale) => setLocale(locale), // la UI cambia al instante
    onSuccess: (data) => queryClient.setQueryData(meKey, data),
    onError: () => setLocale(me.user.locale),
  });
  const signOut = useMutation({
    mutationFn: logout,
    onSettled: async () => {
      queryClient.setQueryData(meKey, null);
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== meKey[0] });
      await navigate({ to: "/login" });
    },
  });

  const roleLabel = role ?? me.user.platform_role ?? undefined;
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="max-w-48 px-2" aria-label={t("user_menu.open")}>
            <span className="truncate">{me.user.name}</span>
            <ChevronDown aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuLabel>
            <div className="font-medium">{me.user.name}</div>
            <div className="text-xs break-all text-muted-foreground">{me.user.email}</div>
            {roleLabel ? (
              <div className="mt-1 text-xs text-muted-foreground" data-testid="user-role">
                {viaPlatformRole
                  ? t("user_menu.role_via_platform", { role: t(`roles.${roleLabel}`) })
                  : t("user_menu.role", { role: t(`roles.${roleLabel}`) })}
              </div>
            ) : null}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuLabel className="text-xs text-muted-foreground">
            {t("user_menu.language")}
          </DropdownMenuLabel>
          <DropdownMenuRadioGroup value={i18n.language} onValueChange={(v) => language.mutate(v)}>
            {SUPPORTED_LOCALES.map((l) => (
              <DropdownMenuRadioItem key={l} value={l}>
                {t(`lang.${l}`)}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setPasswordOpen(true)}>
            <KeyRound className="size-4" aria-hidden />
            {t("user_menu.change_password")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => signOut.mutate()}>
            <LogOut className="size-4" aria-hidden />
            {t("user_menu.logout")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ChangePasswordDialog open={passwordOpen} onOpenChange={setPasswordOpen} />
    </>
  );
}
