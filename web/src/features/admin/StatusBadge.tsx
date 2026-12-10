import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";

export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  const variant =
    status === "active" ? "success" : status === "suspended" || status === "disabled" ? "danger" : "neutral";
  return <Badge variant={variant}>{t(`status.${status}`, { defaultValue: status })}</Badge>;
}
