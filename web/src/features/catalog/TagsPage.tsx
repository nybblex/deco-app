import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Merge, Pencil, Search, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { SearchCombobox } from "@/components/SearchCombobox";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs } from "@/components/ui/tabs";
import { useDebounced } from "@/lib/useDebounced";

import {
  deleteTag,
  invalidateCatalog,
  mergeTag,
  renameTag,
  TAG_KINDS,
  tagsQuery,
  type Tag,
  type TagKind,
} from "./api";
import { useCatalog } from "./useCatalog";

const LIMIT = 100;

/** /catalog/tags: pestañas por tipo; renombrar, unir con otra y borrar. */
export function TagsPage() {
  const { t } = useTranslation();
  const { slug, canEdit } = useCatalog();
  const [kind, setKind] = useState<TagKind>("color");
  const [text, setText] = useState("");
  const q = useDebounced(text.trim(), 300);
  const tags = useQuery(tagsQuery(slug, kind, q, LIMIT));

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <div>
        <h1 className="text-3xl font-semibold">{t("catalog.tags.title")}</h1>
        <p className="text-sm text-muted-foreground">{t("catalog.tags.description")}</p>
      </div>
      <Tabs
        label={t("catalog.tags.kind_label")}
        value={kind}
        onChange={(k) => {
          setKind(k);
          setText("");
        }}
        options={TAG_KINDS.map((k) => ({ value: k, label: t(`catalog.tags.kind.${k}`) }))}
      />
      <div className="relative" role="tabpanel" aria-label={t(`catalog.tags.kind.${kind}`)}>
        <Label htmlFor="tags-search" className="sr-only">
          {t("catalog.tags.search")}
        </Label>
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
          aria-hidden
        />
        <Input
          id="tags-search"
          type="search"
          value={text}
          placeholder={t("catalog.tags.search")}
          onChange={(e) => setText(e.target.value)}
          className="pl-9"
        />
      </div>
      {tags.isPending ? (
        <ListSkeleton />
      ) : tags.isError ? (
        <QueryError error={tags.error} onRetry={() => void tags.refetch()} />
      ) : tags.data.length === 0 ? (
        <EmptyState>{q ? t("catalog.tags.no_results") : t("catalog.tags.empty")}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {tags.data.map((tag) => (
            <TagRow key={tag.id} slug={slug} tag={tag} canEdit={canEdit} />
          ))}
        </ul>
      )}
      {tags.data?.length === LIMIT ? (
        <p className="text-sm text-muted-foreground">{t("catalog.tags.more")}</p>
      ) : null}
    </div>
  );
}

function TagRow({ slug, tag, canEdit }: { slug: string; tag: Tag; canEdit: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(tag.name);
  const [merging, setMerging] = useState(false);
  const [target, setTarget] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const refresh = () => invalidateCatalog(qc, slug, ["tags", "items", "packs"]);
  // Candidatas: las 100 más usadas del mismo tipo (el buscador filtra entre ellas).
  const candidates = useQuery({ ...tagsQuery(slug, tag.kind, "", LIMIT), enabled: merging });

  const rename = useMutation({
    mutationFn: () => renameTag(slug, tag.id, name.trim()),
    onSuccess: async () => {
      setEditing(false);
      await refresh();
    },
  });
  const merge = useMutation({
    mutationFn: () => mergeTag(slug, tag.id, target),
    onSuccess: async (into) => {
      setMerging(false);
      toast(t("catalog.tags.merged", { from: tag.name, into: into.name }));
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteTag(slug, tag.id, tag.usage_count > 0),
    onSuccess: async () => {
      setConfirmDelete(false);
      toast(t("catalog.tags.deleted", { name: tag.name }));
      await refresh();
    },
  });

  const options = (candidates.data ?? [])
    .filter((c) => c.id !== tag.id)
    .map((c) => ({ value: c.id, label: c.name, hint: t("catalog.tags.usage", { count: c.usage_count }) }));

  return (
    <li
      className="flex min-h-12 flex-wrap items-center gap-2 rounded-md border border-border bg-surface px-3 py-1"
      data-testid="tag-row"
    >
      {editing ? (
        <form
          className="flex min-w-0 flex-1 gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) rename.mutate();
          }}
        >
          <Input
            aria-label={t("catalog.tags.rename_label", { name: tag.name })}
            value={name}
            maxLength={60}
            autoFocus
            onChange={(e) => setName(e.target.value)}
          />
          <Button
            type="submit"
            variant="ghost"
            size="icon"
            aria-label={t("common.save")}
            disabled={rename.isPending}
          >
            <Check aria-hidden />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("common.cancel")}
            onClick={() => {
              setEditing(false);
              setName(tag.name);
              rename.reset();
            }}
          >
            <X aria-hidden />
          </Button>
        </form>
      ) : (
        <div className="flex min-w-0 flex-1 flex-col">
          <span className="truncate font-medium">{tag.name}</span>
          <span className="text-xs text-muted-foreground">
            {t("catalog.tags.used_in", { items: tag.item_count, packs: tag.pack_count })}
          </span>
        </div>
      )}
      {canEdit && !editing ? (
        <div className="flex">
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("catalog.tags.rename", { name: tag.name })}
            onClick={() => setEditing(true)}
          >
            <Pencil aria-hidden />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("catalog.tags.merge", { name: tag.name })}
            onClick={() => {
              setTarget("");
              merge.reset();
              setMerging(true);
            }}
          >
            <Merge aria-hidden />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("catalog.tags.delete", { name: tag.name })}
            onClick={() => {
              remove.reset();
              setConfirmDelete(true);
            }}
          >
            <Trash2 aria-hidden />
          </Button>
        </div>
      ) : null}
      {rename.isError ? (
        <div className="basis-full">
          <ErrorMessage error={rename.error} />
        </div>
      ) : null}

      <ConfirmDialog
        open={merging}
        onOpenChange={setMerging}
        title={t("catalog.tags.merge_title", { name: tag.name })}
        description={t("catalog.tags.merge_description")}
        confirmLabel={t("catalog.tags.merge_confirm")}
        pending={merge.isPending}
        error={merge.error}
        confirmDisabled={!target}
        onConfirm={() => merge.mutate()}
      >
        <TagTargetPicker
          label={t("catalog.tags.merge_into")}
          value={target}
          options={options}
          onChange={setTarget}
        />
        <p className="text-sm text-muted-foreground">
          {t("catalog.tags.merge_moves", { items: tag.item_count, packs: tag.pack_count })}
        </p>
      </ConfirmDialog>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t("catalog.tags.delete_title", { name: tag.name })}
        description={
          tag.usage_count
            ? t("catalog.tags.delete_in_use", { items: tag.item_count, packs: tag.pack_count })
            : t("catalog.tags.delete_unused")
        }
        confirmLabel={t("catalog.tags.delete_short")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
      />
    </li>
  );
}

/** Elegir la etiqueta destino (buscador sobre las del mismo tipo). */
function TagTargetPicker({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string; hint?: string }[];
  onChange: (id: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <SearchCombobox
      label={label}
      value={value}
      options={options}
      placeholder={t("catalog.tags.search")}
      onChange={onChange}
    />
  );
}
