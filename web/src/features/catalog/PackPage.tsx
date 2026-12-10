import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { Archive, ArchiveRestore, ChevronLeft, Minus, Plus, Trash2 } from "lucide-react";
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
import { Input } from "@/components/ui/input";
import { formatMoney, fromCents, sumLines, toCents } from "@/lib/money";

import {
  catalogKeys,
  createPack,
  invalidateCatalog,
  packQuery,
  setPackArchived,
  TAG_GROUP,
  TAG_KINDS,
  updatePack,
  type PackDetail,
} from "./api";
import { SaveBar, Section, TextAreaField, UnsavedGuard } from "./FormBits";
import { ImagesSection } from "./ImagesSection";
import type { TagDraft } from "./itemDraft";
import { FormSkeleton } from "./ItemPage";
import { ItemPicker } from "./ItemPicker";
import { TagChipsInput } from "./TagChipsInput";
import { draftKey } from "./uploads";
import { useUploadStore } from "./uploadsContext";
import { useCatalog } from "./useCatalog";

interface Line {
  item_id: string;
  name: string;
  code: string | null;
  status: "active" | "archived";
  rental_price: string;
  quantity: string;
}

interface PackDraft {
  name: string;
  code: string;
  description: string;
  price: string | null;
  price_valid: boolean;
  tags: TagDraft;
  lines: Line[];
}

const emptyPack = (): PackDraft => ({
  name: "",
  code: "",
  description: "",
  price: null,
  price_valid: true,
  tags: { colors: [], styles: [], themes: [], tags: [] },
  lines: [],
});

function packDraft(p: PackDetail): PackDraft {
  return {
    name: p.name,
    code: p.code ?? "",
    description: p.description ?? "",
    price: p.price,
    price_valid: true,
    tags: {
      colors: p.tags.colors.map((t) => t.name),
      styles: p.tags.styles.map((t) => t.name),
      themes: p.tags.themes.map((t) => t.name),
      tags: p.tags.tags.map((t) => t.name),
    },
    lines: p.items.map((l) => ({
      item_id: l.item_id,
      name: l.name,
      code: l.code,
      status: l.status,
      rental_price: l.rental_price,
      quantity: String(l.quantity),
    })),
  };
}

const qty = (v: string) => (/^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 100_000 ? Number(v) : null);
const same = (a: PackDraft, b: PackDraft) => JSON.stringify(a) === JSON.stringify(b);

/** /catalog/packs/new y /catalog/packs/{id}. */
export function PackPage() {
  const { packId } = useParams({ strict: false }) as { packId?: string };
  const { slug } = useCatalog();
  const pack = useQuery({ ...packQuery(slug, packId ?? ""), enabled: !!packId });
  if (!packId) return <PackForm key="new" pack={null} />;
  if (pack.isPending) return <FormSkeleton />;
  if (pack.isError) return <QueryError error={pack.error} onRetry={() => void pack.refetch()} />;
  return <PackForm key={packId} pack={pack.data} />;
}

function PackForm({ pack }: { pack: PackDetail | null }) {
  const { t } = useTranslation();
  const { slug, canEdit, currency, locale } = useCatalog();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const uploads = useUploadStore();
  const draft = draftKey(slug, "packs");
  const serverDraft = useMemo(() => (pack ? packDraft(pack) : emptyPack()), [pack]);
  const [base, setBase] = useState(serverDraft);
  const [form, setForm] = useState(serverDraft);
  const [prevServer, setPrevServer] = useState(serverDraft);
  if (prevServer !== serverDraft) {
    setPrevServer(serverDraft);
    if (same(form, base)) setForm(serverDraft);
    setBase(serverDraft);
  }
  const [submitted, setSubmitted] = useState(false);
  const [confirmArchive, setConfirmArchive] = useState(false);
  const leaving = useRef(false);
  const dirty = !same(form, base);
  const readOnly = !canEdit;

  useEffect(() => () => (pack ? undefined : uploads.clear(draft)), [pack, uploads, draft]);

  const errors = {
    name: !form.name.trim() ? t("validation.required") : undefined,
    price: !form.price_valid ? t("validation.money") : !form.price ? t("validation.required") : undefined,
    lines: !form.lines.length ? t("catalog.pack.needs_items") : undefined,
    qty: form.lines.some((l) => qty(l.quantity) === null) ? t("validation.whole_number") : undefined,
  };
  const valid = !Object.values(errors).some(Boolean);

  // Referencia: Σ precio × cantidad de los elementos (exacto, en centavos).
  const sum = sumLines(form.lines.map((l) => ({ price: l.rental_price, quantity: qty(l.quantity) ?? 0 })));
  const diff = form.price ? fromCents(toCents(sum) - toCents(form.price)) : null;

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: form.name.trim(),
        code: form.code.trim() || null,
        description: form.description.trim() || null,
        price: form.price ?? "0.00",
        items: form.lines.map((l) => ({ item_id: l.item_id, quantity: qty(l.quantity) ?? 1 })),
        tags: form.tags,
      };
      return pack ? updatePack(slug, pack.id, body) : createPack(slug, body);
    },
    onSuccess: async (saved) => {
      qc.setQueryData(catalogKeys.pack(slug, saved.id), saved);
      void invalidateCatalog(qc, slug, ["packs", "items", "tags"]);
      if (!pack) {
        toast(t("catalog.pack.created"));
        uploads.assign(draft, { slug, kind: "packs", id: saved.id });
        leaving.current = true;
        await navigate({
          to: "/$slug/catalog/packs/$packId",
          params: { slug, packId: saved.id },
          replace: true,
        });
      } else {
        toast(t("catalog.form.saved_toast"));
        const fresh = packDraft(saved);
        setBase(fresh);
        setForm(fresh);
      }
    },
  });
  const archive = useMutation({
    mutationFn: () => setPackArchived(slug, pack?.id ?? "", pack?.status === "active"),
    onSuccess: async (saved) => {
      setConfirmArchive(false);
      qc.setQueryData(catalogKeys.pack(slug, saved.id), saved);
      toast(saved.status === "archived" ? t("catalog.pack.archived") : t("catalog.pack.unarchived"));
      await invalidateCatalog(qc, slug, ["packs", "items"]);
    },
  });

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    setSubmitted(true);
    if (!valid || (pack && !dirty) || save.isPending) return;
    save.mutate();
  };
  const setLine = (id: string, patch: Partial<Line>) =>
    setForm((f) => ({ ...f, lines: f.lines.map((l) => (l.item_id === id ? { ...l, ...patch } : l)) }));

  return (
    <form onSubmit={onSubmit} noValidate className="mx-auto flex max-w-3xl flex-col gap-4">
      <UnsavedGuard when={dirty && canEdit} skip={leaving} />
      <div className="flex flex-col gap-2">
        <Link
          to="/$slug/catalog/packs"
          params={{ slug }}
          className="inline-flex min-h-9 items-center gap-1 self-start text-sm text-muted-foreground hover:text-foreground"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("catalog.packs.title")}
        </Link>
        <div className="flex flex-wrap items-start gap-2">
          <h1 className="min-w-0 flex-1 text-3xl font-semibold break-words">
            {pack ? pack.name : t("catalog.pack.new_title")}
          </h1>
          {pack && canEdit ? (
            <Button type="button" variant="outline" onClick={() => setConfirmArchive(true)}>
              {pack.status === "active" ? <Archive aria-hidden /> : <ArchiveRestore aria-hidden />}
              {pack.status === "active" ? t("catalog.pack.archive") : t("catalog.pack.unarchive")}
            </Button>
          ) : null}
        </div>
        {pack?.status === "archived" ? (
          <Badge variant="danger" className="self-start">
            {t("catalog.status.archived")}
          </Badge>
        ) : null}
      </div>

      <ImagesSection slug={slug} kind="packs" ownerId={pack?.id ?? null} draft={draft} canEdit={canEdit} />

      <Section title={t("catalog.item.section.data")}>
        <Field
          label={t("catalog.pack.name")}
          value={form.name}
          required
          maxLength={200}
          readOnly={readOnly}
          error={submitted ? errors.name : undefined}
          onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t("catalog.item.code")}
            hint={t("catalog.item.code_hint")}
            value={form.code}
            maxLength={50}
            readOnly={readOnly}
            onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
          />
          <MoneyInput
            label={t("catalog.pack.price")}
            value={form.price}
            currency={currency}
            locale={locale}
            required
            readOnly={readOnly}
            error={submitted ? errors.price : undefined}
            onChange={({ value, valid: ok }) => setForm((f) => ({ ...f, price: value, price_valid: ok }))}
          />
        </div>
        <TextAreaField
          label={t("catalog.item.description")}
          value={form.description}
          readOnly={readOnly}
          onChange={(v) => setForm((f) => ({ ...f, description: v }))}
        />
      </Section>

      <Section
        title={t("catalog.pack.items")}
        description={canEdit ? t("catalog.pack.items_hint") : undefined}
      >
        {form.lines.length ? (
          <ul className="flex flex-col gap-2">
            {form.lines.map((l) => (
              <li
                key={l.item_id}
                className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2 sm:flex-nowrap"
                data-testid="pack-line"
              >
                <div className="min-w-0 flex-1 basis-full sm:basis-auto">
                  <Link
                    to="/$slug/catalog/items/$itemId"
                    params={{ slug, itemId: l.item_id }}
                    className="block truncate font-medium hover:underline"
                  >
                    {l.name}
                  </Link>
                  <span className="text-xs text-muted-foreground">
                    {l.code ? `${l.code} · ` : ""}
                    {t("catalog.pack.unit_price", { price: formatMoney(l.rental_price, currency, locale) })}
                  </span>
                  {l.status === "archived" ? (
                    <Badge variant="danger" className="ml-2">
                      {t("catalog.status.archived")}
                    </Badge>
                  ) : null}
                </div>
                {canEdit ? (
                  <div className="flex items-center gap-1">
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      aria-label={t("catalog.pack.less", { name: l.name })}
                      disabled={(qty(l.quantity) ?? 1) <= 1}
                      onClick={() =>
                        setLine(l.item_id, { quantity: String(Math.max(1, (qty(l.quantity) ?? 1) - 1)) })
                      }
                    >
                      <Minus aria-hidden />
                    </Button>
                    <Input
                      aria-label={t("catalog.pack.quantity_of", { name: l.name })}
                      inputMode="numeric"
                      value={l.quantity}
                      onChange={(e) => setLine(l.item_id, { quantity: e.target.value.replace(/\D/g, "") })}
                      className="w-16 text-center tabular-nums"
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      aria-label={t("catalog.pack.more", { name: l.name })}
                      onClick={() => setLine(l.item_id, { quantity: String((qty(l.quantity) ?? 0) + 1) })}
                    >
                      <Plus aria-hidden />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      aria-label={t("catalog.pack.remove", { name: l.name })}
                      onClick={() =>
                        setForm((f) => ({ ...f, lines: f.lines.filter((x) => x.item_id !== l.item_id) }))
                      }
                    >
                      <Trash2 aria-hidden />
                    </Button>
                  </div>
                ) : (
                  <span className="text-sm tabular-nums">
                    {t("catalog.item.pack_quantity", { count: Number(l.quantity) })}
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{t("catalog.pack.no_items")}</p>
        )}
        {submitted && (errors.lines || errors.qty) ? (
          <p role="alert" className="text-sm text-danger">
            {errors.lines ?? errors.qty}
          </p>
        ) : null}
        {canEdit ? (
          <ItemPicker
            slug={slug}
            label={t("catalog.pack.add_item")}
            exclude={form.lines.map((l) => l.item_id)}
            onPick={(item) =>
              setForm((f) => ({
                ...f,
                lines: [
                  ...f.lines,
                  {
                    item_id: item.id,
                    name: item.name,
                    code: item.code,
                    status: item.status,
                    rental_price: item.rental_price,
                    quantity: "1",
                  },
                ],
              }))
            }
          />
        ) : null}
        <div
          className="flex flex-col gap-1 rounded-md bg-muted p-3 text-sm"
          aria-live="polite"
          data-testid="pack-sum"
        >
          <span>{t("catalog.pack.sum", { sum: formatMoney(sum, currency, locale) })}</span>
          {diff !== null && form.lines.length ? (
            toCents(diff) > 0n ? (
              <span className="font-medium">
                {t("catalog.pack.savings", { amount: formatMoney(diff, currency, locale) })}
              </span>
            ) : toCents(diff) < 0n ? (
              <span className="text-muted-foreground">
                {t("catalog.pack.over", { amount: formatMoney(diff.replace("-", ""), currency, locale) })}
              </span>
            ) : (
              <span className="text-muted-foreground">{t("catalog.pack.same_price")}</span>
            )
          ) : null}
        </div>
      </Section>

      <Section title={t("catalog.item.section.tags")}>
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

      <ErrorMessage error={save.error} />
      {canEdit ? (
        <SaveBar
          dirty={dirty}
          isNew={!pack}
          saving={save.isPending}
          onSave={() => onSubmit()}
          onDiscard={pack ? () => setForm(base) : undefined}
          label={pack ? undefined : t("catalog.pack.create")}
        />
      ) : null}
      {pack ? (
        <ConfirmDialog
          open={confirmArchive}
          onOpenChange={setConfirmArchive}
          title={
            pack.status === "active"
              ? t("catalog.pack.archive_title", { name: pack.name })
              : t("catalog.pack.unarchive_title", { name: pack.name })
          }
          description={
            pack.status === "active"
              ? t("catalog.pack.archive_description")
              : t("catalog.pack.unarchive_description")
          }
          confirmLabel={pack.status === "active" ? t("catalog.pack.archive") : t("catalog.pack.unarchive")}
          danger={pack.status === "active"}
          pending={archive.isPending}
          error={archive.error}
          onConfirm={() => archive.mutate()}
        />
      ) : null}
    </form>
  );
}
