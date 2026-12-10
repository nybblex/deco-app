import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

export function Brand({ className }: { className?: string }) {
  const { t } = useTranslation();
  return (
    <span className={cn("font-serif text-xl font-semibold tracking-tight text-primary", className)}>
      {t("app.name")}
    </span>
  );
}
