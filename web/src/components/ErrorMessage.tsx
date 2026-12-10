import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { Alert } from "@/components/ui/alert";

/** Muestra el `message` localizado que manda el backend; sin respuesta, uno genérico. */
export function ErrorMessage({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  const message = error instanceof ApiError && error.message ? error.message : t("errors.network");
  return <Alert variant="danger">{message}</Alert>;
}
