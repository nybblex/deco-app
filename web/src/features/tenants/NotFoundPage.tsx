import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Brand } from "@/components/Brand";
import { Button } from "@/components/ui/button";

/** Negocio inexistente o sin acceso (el backend responde igual en los dos casos), o ruta desconocida. */
export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-muted px-4 text-center">
      <Brand className="text-2xl" />
      <h1 className="text-3xl font-semibold">{t("not_found.title")}</h1>
      <p className="max-w-md text-muted-foreground">{t("not_found.description")}</p>
      <Button asChild>
        <Link to="/">{t("not_found.back")}</Link>
      </Button>
    </main>
  );
}
