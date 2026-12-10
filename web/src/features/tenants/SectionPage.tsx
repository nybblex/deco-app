import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import { NotFoundPage } from "./NotFoundPage";
import { SECTIONS } from "./sections";

/** Secciones que llegan en la 4b: por ahora, "Próximamente". Una sección desconocida es 404. */
export function SectionPage() {
  const { t } = useTranslation();
  const { section } = useParams({ from: "/app/$slug/$section" });
  const found = SECTIONS.find((s) => s.path === section && s.path !== "");
  if (!found) return <NotFoundPage />;
  return (
    <Card className="mx-auto max-w-3xl">
      <CardHeader>
        <CardTitle>{t(`nav.${found.id}`)}</CardTitle>
        <CardDescription>{t("nav.soon_description")}</CardDescription>
      </CardHeader>
    </Card>
  );
}
