import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { useToast } from "@/components/toast";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useDebounced } from "@/lib/useDebounced";

import {
  bookingKeys,
  invalidateBookings,
  quoteTermsQuery,
  settingsQuery,
  updateSettings,
  type TermsBlock,
} from "./api";

/**
 * Configuración › Reservas › "Condiciones de la cotización" (MANAGE): el texto que ve y acepta el
 * cliente, con la lista de variables, la vista previa (la arma el backend con valores de ejemplo,
 * igual que en la página del cliente) y "Restaurar texto por defecto".
 */
export function QuoteTermsCard({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const settings = useQuery(settingsQuery(slug));
  const fallback = useQuery(quoteTermsQuery(slug, null));
  return (
    <Card data-testid="terms-card">
      <CardHeader>
        <CardTitle>{t("bookings.terms.title")}</CardTitle>
      </CardHeader>
      <CardContent>
        {settings.data && fallback.data ? (
          <TermsForm
            key={settings.data.quote_terms ?? ""}
            slug={slug}
            saved={settings.data.quote_terms}
            fallback={fallback.data.text}
            variables={fallback.data.variables}
          />
        ) : (
          <Skeleton className="h-40 w-full" />
        )}
      </CardContent>
    </Card>
  );
}

function TermsForm({
  slug,
  saved,
  fallback,
  variables,
}: {
  slug: string;
  saved: string | null;
  fallback: string;
  variables: string[];
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [text, setText] = useState(saved ?? fallback);
  const area = useRef<HTMLTextAreaElement>(null);
  const debounced = useDebounced(text, 400);
  const preview = useQuery(quoteTermsQuery(slug, debounced));
  const isDefault = text.trim() === fallback.trim() || !text.trim();
  const save = useMutation({
    mutationFn: () => updateSettings(slug, { quote_terms: isDefault ? null : text }),
    onSuccess: async (out) => {
      qc.setQueryData(bookingKeys.settings(slug), out);
      toast(t("bookings.terms.saved"));
      await invalidateBookings(qc, slug); // las cotizadas pasan a otra versión
    },
  });
  const insert = (name: string) => {
    const el = area.current;
    const token = `{${name}}`;
    const at = el?.selectionStart ?? text.length;
    const end = el?.selectionEnd ?? at;
    setText((v) => v.slice(0, at) + token + v.slice(end));
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(at + token.length, at + token.length);
    });
  };
  const previewError = preview.error instanceof ApiError ? preview.error : null;
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <p className="text-sm text-muted-foreground">{t("bookings.terms.description")}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="quote-terms">{t("bookings.terms.text")}</Label>
          <Textarea
            id="quote-terms"
            ref={area}
            rows={14}
            maxLength={10_000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="font-mono text-sm"
          />
          <p className="text-xs text-muted-foreground">{t("bookings.terms.format_hint")}</p>
          <div className="flex flex-col gap-1.5">
            <span className="text-sm font-medium">{t("bookings.terms.variables")}</span>
            <span className="text-xs text-muted-foreground">{t("bookings.terms.variables_hint")}</span>
            <ul className="flex flex-wrap gap-2" data-testid="terms-variables">
              {variables.map((v) => (
                <li key={v}>
                  <Button type="button" variant="outline" size="sm" onClick={() => insert(v)}>
                    <code>{`{${v}}`}</code>
                    <span className="text-muted-foreground">{t(`bookings.terms.variable.${v}`)}</span>
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">{t("bookings.terms.preview")}</span>
          <div className="rounded-md border border-border bg-muted/40 p-3" data-testid="terms-preview">
            {previewError ? (
              <Alert variant="danger">{previewError.message}</Alert>
            ) : preview.data ? (
              <TermsBlocks blocks={preview.data.blocks} />
            ) : (
              <Skeleton className="h-24 w-full" />
            )}
          </div>
        </div>
      </div>
      {isDefault ? (
        <p className="text-sm text-muted-foreground">{t("bookings.terms.using_default")}</p>
      ) : null}
      <ErrorMessage error={save.error} />
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          type="button"
          variant="outline"
          disabled={text === fallback}
          onClick={() => setText(fallback)}
        >
          {t("bookings.terms.restore")}
        </Button>
        <Button type="submit" disabled={save.isPending || !!previewError}>
          {t("common.save")}
        </Button>
      </div>
    </form>
  );
}

/** Los bloques de las condiciones (títulos, párrafos y viñetas), como los ve el cliente. */
export function TermsBlocks({ blocks }: { blocks: TermsBlock[] }) {
  return (
    <div className="flex flex-col gap-2 text-sm">
      {blocks.map((b, i) =>
        b.type === "heading" ? (
          <h3 key={i} className="mt-1 font-serif text-base font-semibold first:mt-0">
            {b.text}
          </h3>
        ) : b.type === "list" ? (
          <ul key={i} className="list-disc pl-5">
            {(b.items ?? []).map((item, j) => (
              <li key={j}>{item}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{b.text}</p>
        ),
      )}
    </div>
  );
}
