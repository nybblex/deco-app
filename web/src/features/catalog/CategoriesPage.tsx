import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  Archive,
  ArchiveRestore,
  ArrowDown,
  ArrowUp,
  Check,
  FolderInput,
  FolderPlus,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import { isApiError } from "@/api/client";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { useToast } from "@/components/toast";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { cn } from "@/lib/utils";

import {
  categoriesQuery,
  createCategory,
  deleteCategory,
  descendantIds,
  flattenCategories,
  invalidateCatalog,
  updateCategory,
  type CategoryNode,
} from "./api";
import { useCatalog } from "./useCatalog";

/** /catalog/categories: árbol con conteos; crear, renombrar, mover, ordenar, archivar y borrar. */
export function CategoriesPage() {
  const { t } = useTranslation();
  const { slug, canEdit } = useCatalog();
  const categories = useQuery(categoriesQuery(slug));

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <div>
        <h1 className="text-3xl font-semibold">{t("catalog.categories.title")}</h1>
        <p className="text-sm text-muted-foreground">{t("catalog.categories.description")}</p>
      </div>
      {canEdit ? <NewCategory slug={slug} parentId={null} /> : null}
      {categories.isPending ? (
        <ListSkeleton />
      ) : categories.isError ? (
        <QueryError error={categories.error} onRetry={() => void categories.refetch()} />
      ) : categories.data.length === 0 ? (
        <EmptyState>{t("catalog.categories.empty")}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-1.5" aria-label={t("catalog.categories.title")}>
          {categories.data.map((c, i) => (
            <CategoryRow
              key={c.id}
              slug={slug}
              node={c}
              siblings={categories.data}
              index={i}
              tree={categories.data}
              canEdit={canEdit}
              depth={0}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function NewCategory({
  slug,
  parentId,
  onDone,
}: {
  slug: string;
  parentId: string | null;
  onDone?: () => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => createCategory(slug, name.trim(), parentId),
    onSuccess: async () => {
      setName("");
      await invalidateCatalog(qc, slug, ["categories"]);
      onDone?.();
    },
  });
  const id = parentId ? `new-cat-${parentId}` : "new-cat-root";
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        if (name.trim()) create.mutate();
      }}
    >
      <Label htmlFor={id} className={parentId ? "sr-only" : undefined}>
        {parentId ? t("catalog.categories.new_child") : t("catalog.categories.new_root")}
      </Label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={name}
          maxLength={200}
          autoFocus={!!parentId}
          placeholder={parentId ? t("catalog.categories.new_child") : t("catalog.categories.new_placeholder")}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" disabled={!name.trim() || create.isPending}>
          <Plus aria-hidden />
          {t("catalog.categories.create")}
        </Button>
        {onDone ? (
          <Button type="button" variant="ghost" size="icon" aria-label={t("common.cancel")} onClick={onDone}>
            <X aria-hidden />
          </Button>
        ) : null}
      </div>
      <ErrorMessage error={create.error} />
    </form>
  );
}

/** "No se puede borrar: tiene 4 elementos y 1 subcategoría." a partir de los params de la API. */
function deleteErrorText(error: unknown, t: TFunction): string | null {
  if (!isApiError(error, "catalog.category_not_empty")) return null;
  const items = Number(error.params.items ?? 0);
  const children = Number(error.params.children ?? 0);
  const parts = [
    items ? t("catalog.categories.has_items", { count: items }) : null,
    children ? t("catalog.categories.has_children", { count: children }) : null,
  ].filter(Boolean);
  return t("catalog.categories.cant_delete", { what: parts.join(t("catalog.categories.and")) });
}

function CategoryRow({
  slug,
  node,
  siblings,
  index,
  tree,
  canEdit,
  depth,
}: {
  slug: string;
  node: CategoryNode;
  siblings: CategoryNode[];
  index: number;
  tree: CategoryNode[];
  canEdit: boolean;
  depth: number;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(node.name);
  const [adding, setAdding] = useState(false);
  const [moving, setMoving] = useState(false);
  const [parent, setParent] = useState<string>(node.parent_id ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const refresh = () => invalidateCatalog(qc, slug, ["categories", "items"]);

  const rename = useMutation({
    mutationFn: () => updateCategory(slug, node.id, { name: name.trim() }),
    onSuccess: async () => {
      setEditing(false);
      await refresh();
    },
  });
  const archive = useMutation({
    mutationFn: () => updateCategory(slug, node.id, { archived: !node.archived }),
    onSuccess: async () => {
      toast(node.archived ? t("catalog.categories.unarchived") : t("catalog.categories.archived"));
      await refresh();
    },
  });
  const move = useMutation({
    mutationFn: () => updateCategory(slug, node.id, { parent_id: parent || null }),
    onSuccess: async () => {
      setMoving(false);
      await refresh();
    },
  });
  // Subir/bajar: se renumeran las hermanas en el orden nuevo (solo las que cambian).
  const reorder = useMutation({
    mutationFn: async (dir: -1 | 1) => {
      const order = [...siblings];
      const [moved] = order.splice(index, 1);
      if (!moved) return;
      order.splice(index + dir, 0, moved);
      for (const [position, s] of order.entries()) {
        if (s.position !== position) await updateCategory(slug, s.id, { position });
      }
    },
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: () => deleteCategory(slug, node.id),
    onSuccess: async () => {
      setConfirmDelete(false);
      toast(t("catalog.categories.deleted"));
      await refresh();
    },
  });

  const blocked = descendantIds(node);
  const parents = flattenCategories(tree).filter((c) => !blocked.has(c.id));
  const deleteError = deleteErrorText(remove.error, t);
  const count =
    node.total_item_count !== node.item_count
      ? t("catalog.categories.count_with_children", { count: node.total_item_count, own: node.item_count })
      : t("catalog.categories.count", { count: node.item_count });

  return (
    <li>
      <div
        className={cn(
          "flex min-h-12 flex-wrap items-center gap-2 rounded-md border border-border bg-surface px-2 py-1",
          node.archived && "opacity-70",
        )}
        style={{ marginLeft: `${Math.min(depth, 4) * 1.25}rem` }}
        data-testid="category-row"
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
              aria-label={t("catalog.categories.rename_label", { name: node.name })}
              value={name}
              maxLength={200}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setEditing(false);
                  setName(node.name);
                }
              }}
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
                setName(node.name);
              }}
            >
              <X aria-hidden />
            </Button>
          </form>
        ) : (
          <div className="flex min-w-0 flex-1 flex-col px-1">
            <Link
              to="/$slug/catalog"
              params={{ slug }}
              search={{ cat: node.id }}
              className="truncate font-medium hover:underline"
            >
              {node.name}
            </Link>
            <span className="text-xs text-muted-foreground">{count}</span>
          </div>
        )}
        {node.archived ? <Badge>{t("catalog.categories.archived_badge")}</Badge> : null}
        {canEdit && !editing ? (
          <div className="flex items-center">
            <Button
              variant="ghost"
              size="icon"
              aria-label={t("catalog.categories.up", { name: node.name })}
              disabled={index === 0 || reorder.isPending}
              onClick={() => reorder.mutate(-1)}
            >
              <ArrowUp aria-hidden />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t("catalog.categories.down", { name: node.name })}
              disabled={index === siblings.length - 1 || reorder.isPending}
              onClick={() => reorder.mutate(1)}
            >
              <ArrowDown aria-hidden />
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t("catalog.categories.actions", { name: node.name })}
                >
                  <MoreHorizontal aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={() => setEditing(true)}>
                  <Pencil className="size-4" aria-hidden />
                  {t("catalog.categories.rename")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setAdding(true)}>
                  <FolderPlus className="size-4" aria-hidden />
                  {t("catalog.categories.add_child")}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => {
                    setParent(node.parent_id ?? "");
                    move.reset();
                    setMoving(true);
                  }}
                >
                  <FolderInput className="size-4" aria-hidden />
                  {t("catalog.categories.move")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => archive.mutate()}>
                  {node.archived ? (
                    <ArchiveRestore className="size-4" aria-hidden />
                  ) : (
                    <Archive className="size-4" aria-hidden />
                  )}
                  {node.archived ? t("catalog.categories.unarchive") : t("catalog.categories.archive")}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => {
                    remove.reset();
                    setConfirmDelete(true);
                  }}
                >
                  <Trash2 className="size-4" aria-hidden />
                  {t("catalog.categories.delete")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ) : null}
      </div>
      <div style={{ marginLeft: `${Math.min(depth, 4) * 1.25}rem` }}>
        <ErrorMessage error={rename.error ?? archive.error ?? reorder.error} />
        {adding ? (
          <div className="mt-1.5 ml-5">
            <NewCategory slug={slug} parentId={node.id} onDone={() => setAdding(false)} />
          </div>
        ) : null}
      </div>
      {node.children.length ? (
        <ul className="mt-1.5 flex flex-col gap-1.5">
          {node.children.map((c, i) => (
            <CategoryRow
              key={c.id}
              slug={slug}
              node={c}
              siblings={node.children}
              index={i}
              tree={tree}
              canEdit={canEdit}
              depth={depth + 1}
            />
          ))}
        </ul>
      ) : null}

      <ConfirmDialog
        open={moving}
        onOpenChange={setMoving}
        title={t("catalog.categories.move_title", { name: node.name })}
        confirmLabel={t("catalog.categories.move")}
        pending={move.isPending}
        error={move.error}
        confirmDisabled={(parent || null) === node.parent_id}
        onConfirm={() => move.mutate()}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`move-${node.id}`}>{t("catalog.categories.move_parent")}</Label>
          <Select id={`move-${node.id}`} value={parent} onChange={(e) => setParent(e.target.value)}>
            <option value="">{t("catalog.categories.root")}</option>
            {parents.map((c) => (
              <option key={c.id} value={c.id}>
                {`${"  ".repeat(c.depth)}${c.name}`}
              </option>
            ))}
          </Select>
        </div>
      </ConfirmDialog>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t("catalog.categories.delete_title", { name: node.name })}
        description={t("catalog.categories.delete_description")}
        confirmLabel={t("catalog.categories.delete")}
        danger
        pending={remove.isPending}
        error={deleteError ? undefined : remove.error}
        confirmDisabled={!!deleteError}
        onConfirm={() => remove.mutate()}
      >
        {deleteError ? <Alert variant="danger">{deleteError}</Alert> : null}
      </ConfirmDialog>
    </li>
  );
}
