import { useTranslation } from "react-i18next";

import { Brand } from "@/components/Brand";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Button } from "@/components/ui/button";

/** Error inesperado al cargar una pantalla (por ejemplo, la api no responde). */
export function ErrorPage({ error, reset }: { error: unknown; reset?: () => void }) {
  const { t } = useTranslation();
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-muted px-4 text-center">
      <Brand className="text-2xl" />
      <h1 className="text-3xl font-semibold">{t("errors.title")}</h1>
      <div className="w-full max-w-md">
        <ErrorMessage error={error} />
      </div>
      <Button onClick={() => (reset ? reset() : window.location.reload())}>{t("errors.retry")}</Button>
    </main>
  );
}
