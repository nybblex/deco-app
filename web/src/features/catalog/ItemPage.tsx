import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { Archive, ArchiveRestore, ChevronLeft, Copy, MoreHorizontal } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { MoneyInput } from "@/components/MoneyInput";
import { QueryError } from "@/components/QueryState";
import { useToast } from "@/components/toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";

import {
  catalogKeys,
  createItem,
  invalidateCatalog,
  itemQuery,
  setItemArchived,
  tagNames,
  TAG_GROUP,
  TAG_KINDS,
  updateItem,
  type ItemDetail,
  type Warning,
} from "./api";
import { CategorySelect } from "./CategorySelect";
import { SaveBar, Section, TextAreaField, UnsavedGuard, Warnings } from "./FormBits";
import { ImagesSection } from "./ImagesSection";
import {
  draftFromItem,
  draftToCreate,
  draftToPatch,
  emptyDraft,
  sameDraft,
  validateDraft,
  type ItemDraft,
} from "./itemDraft";
import { ItemPacksSection, RelationsSection, UnitsTable } from "./ItemSections";
import { TagChipsInput } from "./TagChipsInput";
import { draftKey } from "./uploads";
import { useUploadStore } from "./uploadsContext";
import { useCatalog } from "./useCatalog";

const DIMENSIONS = ["length_cm", "width_cm", "height_cm"] as const;

/** /catalog/items/new y /catalog/items/{id}: la misma ficha para crear y editar. */
export function ItemPage() {
  const { itemId } = useParams({ strict: false }) as { itemId?: string };
  const { slug } = useCatalog();
  const item = useQuery({ ...itemQuery(slug, itemId ?? ""), enabled: !!itemId });
  if (!itemId) return <ItemForm key="new" item={null} />;
  if (item.isPending) return <FormSkeleton />;
  if (item.isError) return <QueryError error={item.error} onRetry={() => void item.refetch()} />;
  return <ItemForm key={itemId} item={item.data} />;
}

export function FormSkeleton() {
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4" aria-busy="true">
      <Skeleton className="h-10 w-2/3" />
      <Skeleton className="h-48 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

function ItemForm({ item }: { item: ItemDetail | null }) {
  const { t } = useTranslation();
  const { slug, canEdit, currency, locale } = useCatalog();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const uploads = useUploadStore();
  const draft = draftKey(slug, "items");

  const serverDraft = useMemo(() => (item ? draftFromItem(item, locale) : emptyDraft()), [item, locale]);
  const [base, setBase] = useState<ItemDraft>(serverDraft);
  const [form, setForm] = useState<ItemDraft>(serverDraft);
  const [submitted, setSubmitted] = useState(false);
  const [warnings, setWarnings] = useState<Warning[]>([]);
  const leaving = useRef(false);
  const dirty = !sameDraft(form, base);

  // Datos nuevos del servidor (otra pestaña, fotos, unidades): se toman si no hay cambios sin guardar.
  const [prevServer, setPrevServer] = useState(serverDraft);
  if (prevServer !== serverDraft) {
    setPrevServer(serverDraft);
    if (sameDraft(form, base)) setForm(serverDraft);
    setBase(serverDraft);
  }

  // Elemento nuevo que no se guardó: las fotos elegidas se descartan al salir.
  useEffect(() => () => (item ? undefined : uploads.clear(draft)), [item, uploads, draft]);

  const errors = validateDraft(form, locale);
  const valid = Object.keys(errors).length === 0;
  const err = (f: keyof ItemDraft) => {
    const key = errors[f];
    return submitted && key ? t(key) : undefined;
  };
  const set = <K extends keyof ItemDraft>(k: K, v: ItemDraft[K]) => setForm((f) => ({ ...f, [k]: v }));

  const save = useMutation({
    mutationFn: async () => {
      if (!item) return createItem(slug, draftToCreate(form, locale));
      return updateItem(slug, item.id, draftToPatch(form, base, locale));
    },
    onSuccess: async (saved) => {
      setWarnings(saved.warnings);
      qc.setQueryData(catalogKeys.item(slug, saved.id), { ...saved, warnings: [] });
      void invalidateCatalog(qc, slug, ["items", "packs", "categories", "tags"]);
      if (!item) {
        toast(t("catalog.item.created"));
        // Las fotos elegidas antes de guardar arrancan ahora, con el id nuevo.
        uploads.assign(draft, { slug, kind: "items", id: saved.id });
        leaving.current = true;
        await navigate({
          to: "/$slug/catalog/items/$itemId",
          params: { slug, itemId: saved.id },
          replace: true,
        });
      } else {
        toast(t("catalog.form.saved_toast"));
        const fresh = draftFromItem(saved, locale);
        setBase(fresh);
        setForm(fresh);
      }
    },
  });

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    setSubmitted(true);
    if (!valid || (item && !dirty) || save.isPending) return;
    save.mutate();
  };

  const readOnly = !canEdit;
  const tracked = item?.track_units ?? false;

  return (
    <form onSubmit={onSubmit} noValidate className="mx-auto flex max-w-3xl flex-col gap-4">
      <UnsavedGuard when={dirty && canEdit} skip={leaving} />
      <div className="flex flex-col gap-2">
        <Link
          to="/$slug/catalog"
          params={{ slug }}
          className="inline-flex min-h-9 items-center gap-1 self-start text-sm text-muted-foreground hover:text-foreground"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("catalog.items.title")}
        </Link>
        <div className="flex items-start gap-2">
          <h1 className="min-w-0 flex-1 text-3xl font-semibold break-words">
            {item ? item.name : t("catalog.item.new_title")}
          </h1>
          {item && canEdit ? <ItemActions item={item} onWarnings={setWarnings} /> : null}
        </div>
        {item?.status === "archived" ? (
          <Badge variant="danger" className="self-start">
            {t("catalog.status.archived")}
          </Badge>
        ) : null}
      </div>

      <Warnings warnings={warnings} />

      <ImagesSection slug={slug} kind="items" ownerId={item?.id ?? null} draft={draft} canEdit={canEdit} />

      <Section title={t("catalog.item.section.data")}>
        <Field
          label={t("catalog.item.name")}
          value={form.name}
          required
          maxLength={200}
          readOnly={readOnly}
          error={err("name")}
          onChange={(e) => set("name", e.target.value)}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t("catalog.item.code")}
            hint={t("catalog.item.code_hint")}
            value={form.code}
            maxLength={50}
            readOnly={readOnly}
            onChange={(e) => set("code", e.target.value)}
          />
          <CategorySelect
            slug={slug}
            label={t("catalog.item.category")}
            value={form.category_id}
            onChange={(v) => set("category_id", v)}
            noneLabel={t("catalog.item.no_category")}
            canCreate={canEdit}
            disabled={readOnly}
          />
        </div>
        <TextAreaField
          label={t("catalog.item.description")}
          value={form.description}
          readOnly={readOnly}
          onChange={(v) => set("description", v)}
        />
      </Section>

      <Section title={t("catalog.item.section.price")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <MoneyInput
            label={t("catalog.item.rental_price")}
            hint={t("catalog.item.rental_price_hint")}
            value={form.rental_price}
            currency={currency}
            locale={locale}
            required
            readOnly={readOnly}
            error={err("rental_price")}
            onChange={({ value, valid: ok }) =>
              setForm((f) => ({ ...f, rental_price: value, rental_price_valid: ok }))
            }
          />
          <MoneyInput
            label={t("catalog.item.replacement_cost")}
            hint={t("catalog.item.replacement_cost_hint")}
            value={form.replacement_cost}
            currency={currency}
            locale={locale}
            readOnly={readOnly}
            error={err("replacement_cost")}
            onChange={({ value, valid: ok }) =>
              setForm((f) => ({ ...f, replacement_cost: value, replacement_cost_valid: ok }))
            }
          />
        </div>
        <div className="flex items-start justify-between gap-4 rounded-md border border-border p-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor="track-units">{t("catalog.item.track_units")}</Label>
            <p id="track-units-hint" className="text-sm text-muted-foreground">
              {t("catalog.item.track_units_hint")}
            </p>
          </div>
          <Switch
            id="track-units"
            checked={form.track_units}
            onCheckedChange={(v) => set("track_units", v)}
            disabled={readOnly}
            aria-describedby="track-units-hint"
          />
        </div>
        {form.track_units ? (
          <div className="flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <span className="text-sm font-medium">{t("catalog.item.stock")}</span>
              <span className="text-2xl font-semibold tabular-nums">{item?.stock_quantity ?? 0}</span>
              <p className="text-sm text-muted-foreground">{t("catalog.item.stock_from_units")}</p>
            </div>
            {item && tracked ? (
              <UnitsTable slug={slug} item={item} canEdit={canEdit} />
            ) : (
              <p className="rounded-md bg-muted p-3 text-sm">{t("catalog.item.units_after_save")}</p>
            )}
          </div>
        ) : (
          <Field
            label={t("catalog.item.stock")}
            hint={t("catalog.item.stock_hint")}
            value={form.stock_quantity}
            inputMode="numeric"
            readOnly={readOnly}
            error={err("stock_quantity")}
            onChange={(e) => set("stock_quantity", e.target.value)}
          />
        )}
      </Section>

      <Section title={t("catalog.item.section.measures")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t("catalog.item.size_label")}
            hint={t("catalog.item.size_label_hint")}
            value={form.size_label}
            maxLength={100}
            readOnly={readOnly}
            onChange={(e) => set("size_label", e.target.value)}
          />
          <Field
            label={t("catalog.item.material")}
            value={form.material}
            maxLength={100}
            readOnly={readOnly}
            onChange={(e) => set("material", e.target.value)}
          />
          <Field
            label={t("catalog.item.weight_kg")}
            value={form.weight_kg}
            inputMode="decimal"
            readOnly={readOnly}
            error={err("weight_kg")}
            onChange={(e) => set("weight_kg", e.target.value)}
          />
          <Field
            label={t("catalog.item.setup_minutes")}
            value={form.setup_minutes}
            inputMode="numeric"
            readOnly={readOnly}
            error={err("setup_minutes")}
            onChange={(e) => set("setup_minutes", e.target.value)}
          />
        </div>
        <div className="grid grid-cols-3 gap-2 sm:gap-4">
          {DIMENSIONS.map((f) => (
            <Field
              key={f}
              label={t(`catalog.item.${f}`)}
              value={form[f]}
              inputMode="decimal"
              readOnly={readOnly}
              error={err(f)}
              onChange={(e) => set(f, e.target.value)}
            />
          ))}
        </div>
      </Section>

      <Section
        title={t("catalog.item.section.tags")}
        description={canEdit ? t("catalog.item.tags_hint") : undefined}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {TAG_KINDS.map((k) => (
            <TagChipsInput
              key={k}
              slug={slug}
              kind={k}
              label={t(`catalog.tags.kind.${k}`)}
              value={form.tags[TAG_GROUP[k]]}
              readOnly={readOnly}
              onChange={(names) => setForm((f) => ({ ...f, tags: { ...f.tags, [TAG_GROUP[k]]: names } }))}
            />
          ))}
        </div>
      </Section>

      {item ? <RelationsSection slug={slug} item={item} canEdit={canEdit} /> : null}
      {item ? <ItemPacksSection slug={slug} item={item} /> : null}

      <Section title={t("catalog.item.section.notes")}>
        <TextAreaField
          label={t("catalog.item.notes")}
          hint={t("catalog.item.notes_hint")}
          value={form.notes}
          readOnly={readOnly}
          onChange={(v) => set("notes", v)}
        />
      </Section>

      {submitted && !valid ? <ErrorMessageText text={t("catalog.form.fix_errors")} /> : null}
      <ErrorMessage error={save.error} />
      {canEdit ? (
        <SaveBar
          dirty={dirty}
          isNew={!item}
          saving={save.isPending}
          onSave={() => onSubmit()}
          onDiscard={item ? () => setForm(base) : undefined}
          label={item ? undefined : t("catalog.item.create")}
        />
      ) : null}
    </form>
  );
}

function ErrorMessageText({ text }: { text: string }) {
  return (
    <p role="alert" className="text-sm text-danger">
      {text}
    </p>
  );
}

/** Archivar/desarchivar y duplicar. */
function ItemActions({ item, onWarnings }: { item: ItemDetail; onWarnings: (w: Warning[]) => void }) {
  const { t } = useTranslation();
  const { slug } = useCatalog();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState<"archive" | "unarchive" | "duplicate" | null>(null);
  const archived = item.status === "archived";
  const activePacks = item.packs.filter((p) => p.status === "active");

  const archive = useMutation({
    mutationFn: () => setItemArchived(slug, item.id, !archived),
    onSuccess: async (saved) => {
      setConfirm(null);
      onWarnings(saved.warnings);
      qc.setQueryData(catalogKeys.item(slug, item.id), { ...saved, warnings: [] });
      toast(archived ? t("catalog.item.unarchived") : t("catalog.item.archived"));
      await invalidateCatalog(qc, slug, ["items", "packs", "categories"]);
    },
  });
  const duplicate = useMutation({
    mutationFn: () =>
      createItem(slug, {
        name: t("catalog.item.copy_name", { name: item.name }).slice(0, 200),
        code: null,
        description: item.description,
        category_id: item.category?.id ?? null,
        size_label: item.size_label,
        material: item.material,
        weight_kg: item.weight_kg,
        length_cm: item.length_cm,
        width_cm: item.width_cm,
        height_cm: item.height_cm,
        stock_quantity: item.stock_quantity,
        track_units: false,
        rental_price: item.rental_price,
        replacement_cost: item.replacement_cost,
        setup_minutes: item.setup_minutes,
        notes: item.notes,
        tags: tagNames(item.tags),
      }),
    onSuccess: async (copy) => {
      setConfirm(null);
      toast(t("catalog.item.duplicated"));
      await invalidateCatalog(qc, slug, ["items", "categories", "tags"]);
      await navigate({ to: "/$slug/catalog/items/$itemId", params: { slug, itemId: copy.id } });
    },
  });

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="outline" size="icon" aria-label={t("catalog.item.actions")}>
            <MoreHorizontal aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => setConfirm("duplicate")}>
            <Copy className="size-4" aria-hidden />
            {t("catalog.item.duplicate")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => setConfirm(archived ? "unarchive" : "archive")}>
            {archived ? (
              <ArchiveRestore className="size-4" aria-hidden />
            ) : (
              <Archive className="size-4" aria-hidden />
            )}
            {archived ? t("catalog.item.unarchive") : t("catalog.item.archive")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog
        open={confirm === "archive" || confirm === "unarchive"}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={
          archived
            ? t("catalog.item.unarchive_title", { name: item.name })
            : t("catalog.item.archive_title", { name: item.name })
        }
        description={
          archived
            ? t("catalog.item.unarchive_description")
            : activePacks.length
              ? t("catalog.item.archive_in_packs", {
                  count: activePacks.length,
                  names: activePacks.map((p) => p.name).join(", "),
                })
              : t("catalog.item.archive_description")
        }
        confirmLabel={archived ? t("catalog.item.unarchive") : t("catalog.item.archive")}
        danger={!archived}
        pending={archive.isPending}
        error={archive.error}
        onConfirm={() => archive.mutate()}
      />
      <ConfirmDialog
        open={confirm === "duplicate"}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={t("catalog.item.duplicate_title", { name: item.name })}
        description={t("catalog.item.duplicate_description")}
        confirmLabel={t("catalog.item.duplicate")}
        pending={duplicate.isPending}
        error={duplicate.error}
        onConfirm={() => duplicate.mutate()}
      />
    </>
  );
}
