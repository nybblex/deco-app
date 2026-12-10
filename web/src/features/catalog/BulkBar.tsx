import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Archive, FolderTree, Tag as TagIcon, Tags, X, DollarSign } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { MoneyInput } from "@/components/MoneyInput";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";

import { bulkUpdateItems, invalidateCatalog, TAG_GROUP, TAG_KINDS, type BulkSet, type TagKind } from "./api";
import { CategorySelect } from "./CategorySelect";
import { TagChipsInput } from "./TagChipsInput";
import { useCatalog } from "./useCatalog";

type Action = "category" | "price" | "add_tags" | "remove_tags" | "archive";

/**
 * Barra fija abajo con la cantidad seleccionada y las acciones en lote. Cada acción abre una
 * confirmación con la cantidad; al terminar, aviso y refresco del listado.
 */
export function BulkBar({ slug, ids, onClear }: { slug: string; ids: string[]; onClear: () => void }) {
  const { t } = useTranslation();
  const [action, setAction] = useState<Action | null>(null);
  const count = ids.length;
  const actions: { id: Action; icon: typeof Archive }[] = [
    { id: "category", icon: FolderTree },
    { id: "price", icon: DollarSign },
    { id: "add_tags", icon: Tags },
    { id: "remove_tags", icon: TagIcon },
    { id: "archive", icon: Archive },
  ];
  return (
    <div
      role="region"
      aria-label={t("catalog.bulk.bar")}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface shadow-lg md:left-60"
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-2 px-3 py-2 sm:px-6">
        <span className="min-w-0 flex-1 font-medium" aria-live="polite">
          {t("catalog.bulk.selected", { count })}
        </span>
        <div className="grid w-full grid-cols-2 gap-1 sm:flex sm:w-auto sm:flex-wrap">
          {actions.map((a) => (
            <Button
              key={a.id}
              variant={a.id === "archive" ? "outline" : "ghost"}
              size="sm"
              disabled={!count}
              onClick={() => setAction(a.id)}
              className="shrink-0 justify-start sm:justify-center"
            >
              <a.icon aria-hidden />
              {t(`catalog.bulk.action.${a.id}`)}
            </Button>
          ))}
          <Button
            variant="ghost"
            size="sm"
            onClick={onClear}
            aria-label={t("catalog.bulk.cancel")}
            className="shrink-0"
          >
            <X aria-hidden />
          </Button>
        </div>
      </div>
      {action ? (
        <BulkDialog
          slug={slug}
          ids={ids}
          action={action}
          onClose={() => setAction(null)}
          onDone={() => {
            setAction(null);
            onClear();
          }}
        />
      ) : null}
    </div>
  );
}

function BulkDialog({
  slug,
  ids,
  action,
  onClose,
  onDone,
}: {
  slug: string;
  ids: string[];
  action: Action;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const { currency, locale } = useCatalog();
  const count = ids.length;
  const [category, setCategory] = useState<string | null>(null);
  const [price, setPrice] = useState<{ value: string | null; valid: boolean }>({ value: null, valid: true });
  const [kind, setKind] = useState<TagKind>("color");
  const [names, setNames] = useState<string[]>([]);

  const body = (): BulkSet => {
    switch (action) {
      case "category":
        return { category_id: category };
      case "price":
        return { rental_price: price.value };
      case "add_tags":
        return { add_tags: { [TAG_GROUP[kind]]: names } };
      case "remove_tags":
        return { remove_tags: { [TAG_GROUP[kind]]: names } };
      case "archive":
        return { status: "archived" };
    }
  };
  const ready =
    action === "price"
      ? price.valid && price.value !== null
      : action.endsWith("_tags")
        ? names.length > 0
        : true;

  const mutation = useMutation({
    mutationFn: () => bulkUpdateItems(slug, ids, body()),
    onSuccess: async (res) => {
      toast(t("catalog.bulk.done", { count: res.updated }));
      for (const w of res.warnings) toast(w.message, "danger");
      await invalidateCatalog(qc, slug, ["items", "packs", "categories", "tags"]);
      onDone();
    },
  });

  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title={t(`catalog.bulk.title.${action}`, { count })}
      description={action === "archive" ? t("catalog.bulk.archive_description") : undefined}
      confirmLabel={t("catalog.bulk.apply", { count })}
      danger={action === "archive"}
      pending={mutation.isPending}
      confirmDisabled={!ready}
      error={mutation.error}
      onConfirm={() => mutation.mutate()}
    >
      {action === "category" ? (
        <CategorySelect
          slug={slug}
          label={t("catalog.item.category")}
          value={category}
          onChange={setCategory}
          noneLabel={t("catalog.item.no_category")}
        />
      ) : null}
      {action === "price" ? (
        <MoneyInput
          label={t("catalog.item.rental_price")}
          value={price.value}
          onChange={setPrice}
          currency={currency}
          locale={locale}
          required
        />
      ) : null}
      {action === "add_tags" || action === "remove_tags" ? (
        <>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="bulk-tag-kind">{t("catalog.tags.kind_label")}</Label>
            <Select
              id="bulk-tag-kind"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value as TagKind);
                setNames([]);
              }}
            >
              {TAG_KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`catalog.tags.kind.${k}`)}
                </option>
              ))}
            </Select>
          </div>
          <TagChipsInput
            key={kind}
            slug={slug}
            kind={kind}
            label={t("catalog.bulk.tags_label")}
            value={names}
            onChange={setNames}
          />
        </>
      ) : null}
    </ConfirmDialog>
  );
}
