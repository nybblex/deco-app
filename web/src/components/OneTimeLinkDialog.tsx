import { Check, Copy, Share2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

export type OneTimeLinkKind = "invitation" | "activation" | "reset";

export interface OneTimeLink {
  kind: OneTimeLinkKind;
  link: string;
  expiresAt: string;
  /** Para quién es (email): va en el texto y al compartir. */
  recipient?: string;
}

/**
 * Link de un solo uso (invitación, activación, reset). Se muestra UNA vez: al cerrar, quien lo
 * abrió tiene que tirar el link (pasar `value={null}`); para verlo de nuevo hay que reenviar o
 * regenerar. Copiar con confirmación visual; "Compartir" con navigator.share si existe (celular).
 */
export function OneTimeLinkDialog({
  value,
  onClose,
  formatExpiry,
}: {
  value: OneTimeLink | null;
  onClose: () => void;
  formatExpiry: (iso: string) => string;
}) {
  const { t } = useTranslation();
  // Se guarda QUÉ link se copió: con un link nuevo, "Copiado" vuelve solo a "Copiar".
  const [copiedLink, setCopiedLink] = useState<string | null>(null);
  const copied = value !== null && copiedLink === value.link;
  const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";

  const copy = async () => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value.link);
      setCopiedLink(value.link);
    } catch {
      setCopiedLink(null);
    }
  };
  const share = async () => {
    if (!value) return;
    try {
      await navigator.share({ title: t(`link.share_title.${value.kind}`), url: value.link });
    } catch {
      // Cancelado por el usuario: nada que hacer.
    }
  };

  return (
    <Dialog open={value !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent closeLabel={t("common.close")}>
        {value ? (
          <>
            <DialogTitle>{t(`link.title.${value.kind}`)}</DialogTitle>
            <DialogDescription className="mt-1">
              {value.recipient
                ? t(`link.description.${value.kind}`, { email: value.recipient })
                : t("link.description.generic")}
            </DialogDescription>
            <div className="mt-4 flex flex-col gap-3">
              <Input
                readOnly
                value={value.link}
                aria-label={t("link.label")}
                onFocus={(e) => e.target.select()}
              />
              <div className="flex flex-col gap-2 sm:flex-row">
                <Button onClick={copy} className="flex-1" aria-live="polite">
                  {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
                  {copied ? t("link.copied") : t("link.copy")}
                </Button>
                {canShare ? (
                  <Button variant="outline" onClick={share} className="flex-1">
                    <Share2 aria-hidden />
                    {t("link.share")}
                  </Button>
                ) : null}
              </div>
              <p className="flex gap-2 rounded-md bg-muted p-3 text-sm">
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
                <span>{t("link.once", { expires: formatExpiry(value.expiresAt) })}</span>
              </p>
              <Button variant="outline" onClick={onClose}>
                {t("link.done")}
              </Button>
            </div>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
