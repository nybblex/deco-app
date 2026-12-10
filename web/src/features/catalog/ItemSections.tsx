import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";

import {
  addRelation,
  catalogKeys,
  createUnit,
  deleteUnit,
  invalidateCatalog,
  RELATION_KINDS,
  removeRelation,
  UNIT_STATUSES,
  updateUnit,
  type ItemDetail,
  type RelationKind,
  type Unit,
  type UnitStatus,
} from "./api";
import { Section } from "./FormBits";
import { ItemPicker } from "./ItemPicker";

function useRefreshItem(slug: string, itemId: string) {
  const qc = useQueryClient();
  return async () => {
    await qc.invalidateQueries({ queryKey: catalogKeys.item(slug, itemId) });
    await invalidateCatalog(qc, slug, ["items", "packs"]);
  };
}

// ---------------------------------------------------------------------- unidades

/** Unidades individuales (código, estado, notas). El stock del elemento sale de acá. */
export function UnitsTable({ slug, item, canEdit }: { slug: string; item: ItemDetail; canEdit: boolean }) {
  const { t } = useTranslation();
  const refresh = useRefreshItem(slug, item.id);
  const [code, setCode] = useState("");
  const [status, setStatus] = useState<UnitStatus>("available");
  const create = useMutation({
    mutationFn: () => createUnit(slug, item.id, { code: code.trim(), status }),
    onSuccess: async () => {
      setCode("");
      setStatus("available");
      await refresh();
    },
  });
  return (
    <div className="flex flex-col gap-3">
      {item.units.length ? (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full min-w-[32rem] text-left text-sm">
            <thead className="border-b border-border text-muted-foreground">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("catalog.units.code")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("catalog.units.status")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("catalog.units.notes")}
                </th>
                {canEdit ? (
                  <th scope="col" className="w-12 px-3 py-2">
                    <span className="sr-only">{t("catalog.units.actions")}</span>
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {item.units.map((u) => (
                <UnitRow
                  key={u.id}
                  slug={slug}
                  itemId={item.id}
                  unit={u}
                  canEdit={canEdit}
                  onChanged={refresh}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">{t("catalog.units.none")}</p>
      )}
      {canEdit ? (
        <form
          className="flex flex-col gap-2 sm:flex-row sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (code.trim()) create.mutate();
          }}
        >
          <div className="flex flex-1 flex-col gap-1.5">
            <Label htmlFor="unit-new-code">{t("catalog.units.new_code")}</Label>
            <Input id="unit-new-code" value={code} maxLength={50} onChange={(e) => setCode(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5 sm:w-44">
            <Label htmlFor="unit-new-status">{t("catalog.units.status")}</Label>
            <Select
              id="unit-new-status"
              value={status}
              onChange={(e) => setStatus(e.target.value as UnitStatus)}
            >
              {UNIT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t(`catalog.units.status_${s}`)}
                </option>
              ))}
            </Select>
          </div>
          <Button type="submit" variant="outline" disabled={!code.trim() || create.isPending}>
            <Plus aria-hidden />
            {t("catalog.units.add")}
          </Button>
        </form>
      ) : null}
      <ErrorMessage error={create.error} />
    </div>
  );
}

function UnitRow({
  slug,
  itemId,
  unit,
  canEdit,
  onChanged,
}: {
  slug: string;
  itemId: string;
  unit: Unit;
  canEdit: boolean;
  onChanged: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(unit.code);
  const [notes, setNotes] = useState(unit.notes ?? "");
  const [confirm, setConfirm] = useState(false);
  const update = useMutation({
    mutationFn: (body: { code?: string; status?: UnitStatus; notes?: string | null }) =>
      updateUnit(slug, itemId, unit.id, body),
    onSuccess: onChanged,
    onError: () => {
      setCode(unit.code);
      setNotes(unit.notes ?? "");
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteUnit(slug, itemId, unit.id),
    onSuccess: async () => {
      setConfirm(false);
      await onChanged();
    },
  });
  if (!canEdit) {
    return (
      <tr className="border-b border-border last:border-0">
        <td className="px-3 py-2 font-medium">{unit.code}</td>
        <td className="px-3 py-2">{t(`catalog.units.status_${unit.status}`)}</td>
        <td className="px-3 py-2 text-muted-foreground">{unit.notes ?? "—"}</td>
      </tr>
    );
  }
  return (
    <>
      <tr className="border-b border-border last:border-0">
        <td className="px-2 py-1.5">
          <Input
            aria-label={t("catalog.units.code_of", { code: unit.code })}
            value={code}
            maxLength={50}
            onChange={(e) => setCode(e.target.value)}
            onBlur={() => {
              if (code.trim() && code.trim() !== unit.code) update.mutate({ code: code.trim() });
              else setCode(unit.code);
            }}
          />
        </td>
        <td className="px-2 py-1.5">
          <Select
            aria-label={t("catalog.units.status_of", { code: unit.code })}
            value={unit.status}
            onChange={(e) => update.mutate({ status: e.target.value as UnitStatus })}
          >
            {UNIT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`catalog.units.status_${s}`)}
              </option>
            ))}
          </Select>
        </td>
        <td className="px-2 py-1.5">
          <Input
            aria-label={t("catalog.units.notes_of", { code: unit.code })}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            onBlur={() => {
              if (notes.trim() !== (unit.notes ?? "")) update.mutate({ notes: notes.trim() || null });
            }}
          />
        </td>
        <td className="px-2 py-1.5">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("catalog.units.delete", { code: unit.code })}
            onClick={() => setConfirm(true)}
          >
            <Trash2 aria-hidden />
          </Button>
          <ConfirmDialog
            open={confirm}
            onOpenChange={setConfirm}
            title={t("catalog.units.delete_title", { code: unit.code })}
            description={t("catalog.units.delete_description")}
            confirmLabel={t("catalog.units.delete_short")}
            danger
            pending={remove.isPending}
            error={remove.error}
            onConfirm={() => remove.mutate()}
          />
        </td>
      </tr>
      {update.isError ? (
        <tr>
          <td colSpan={4} className="px-2 pb-2">
            <ErrorMessage error={update.error} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

// -------------------------------------------------------------------- relaciones

interface RelationRow {
  key: string;
  label: string; // tipo, en lenguaje del rubro
  other: ItemDetail["relations"]["outgoing"][number]["item"];
  remove: { itemId: string; relatedId: string; kind: RelationKind };
}

/** Relaciones agrupadas por tipo, con link al otro elemento. */
export function RelationsSection({
  slug,
  item,
  canEdit,
}: {
  slug: string;
  item: ItemDetail;
  canEdit: boolean;
}) {
  const { t } = useTranslation();
  const refresh = useRefreshItem(slug, item.id);
  const [kind, setKind] = useState<RelationKind>("goes_with");
  const add = useMutation({
    mutationFn: (relatedId: string) => addRelation(slug, item.id, relatedId, kind),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (r: RelationRow["remove"]) => removeRelation(slug, r.itemId, r.relatedId, r.kind),
    onSuccess: refresh,
  });

  const groups: { key: string; title: string; rows: RelationRow[] }[] = [
    ...RELATION_KINDS.map((k) => ({
      key: `out-${k}`,
      title: t(`catalog.relations.out.${k}`),
      rows: item.relations.outgoing
        .filter((r) => r.kind === k)
        .map((r) => ({
          key: `${r.item.id}-${k}`,
          label: t(`catalog.relations.out.${k}`),
          other: r.item,
          remove: { itemId: item.id, relatedId: r.item.id, kind: k },
        })),
    })),
    ...(["requires", "substitutes"] as const).map((k) => ({
      key: `in-${k}`,
      title: t(`catalog.relations.in.${k}`),
      rows: item.relations.incoming
        .filter((r) => r.kind === k)
        .map((r) => ({
          key: `in-${r.item.id}-${k}`,
          label: t(`catalog.relations.in.${k}`),
          other: r.item,
          remove: { itemId: r.item.id, relatedId: item.id, kind: k },
        })),
    })),
  ].filter((g) => g.rows.length);

  const exclude = [item.id];
  return (
    <Section title={t("catalog.relations.title")} description={t("catalog.relations.description")}>
      {groups.length ? (
        <div className="flex flex-col gap-4">
          {groups.map((g) => (
            <div key={g.key} className="flex flex-col gap-2">
              <h3 className="font-sans text-sm font-semibold text-muted-foreground">{g.title}</h3>
              <ul className="flex flex-col gap-1.5">
                {g.rows.map((r) => (
                  <li
                    key={r.key}
                    className="flex min-h-11 items-center gap-2 rounded-md border border-border px-3"
                  >
                    <Link
                      to="/$slug/catalog/items/$itemId"
                      params={{ slug, itemId: r.other.id }}
                      className="min-w-0 flex-1 truncate font-medium hover:underline"
                    >
                      {r.other.name}
                    </Link>
                    {r.other.code ? (
                      <span className="text-xs text-muted-foreground">{r.other.code}</span>
                    ) : null}
                    {r.other.status === "archived" ? (
                      <Badge variant="danger">{t("catalog.status.archived")}</Badge>
                    ) : null}
                    {canEdit ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label={t("catalog.relations.remove", { kind: r.label, name: r.other.name })}
                        onClick={() => remove.mutate(r.remove)}
                        disabled={remove.isPending}
                      >
                        <Trash2 aria-hidden />
                      </Button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">{t("catalog.relations.none")}</p>
      )}
      {canEdit ? (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <div className="flex flex-col gap-1.5 sm:w-64">
            <Label htmlFor="relation-kind">{t("catalog.relations.kind")}</Label>
            <Select id="relation-kind" value={kind} onChange={(e) => setKind(e.target.value as RelationKind)}>
              {RELATION_KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`catalog.relations.out.${k}`)}
                </option>
              ))}
            </Select>
          </div>
          <ItemPicker
            slug={slug}
            label={t("catalog.relations.add")}
            exclude={exclude}
            onPick={(other) => add.mutate(other.id)}
            disabled={add.isPending}
          />
        </div>
      ) : null}
      <ErrorMessage error={add.error ?? remove.error} />
    </Section>
  );
}

// ------------------------------------------------------------------------- packs

export function ItemPacksSection({ slug, item }: { slug: string; item: ItemDetail }) {
  const { t } = useTranslation();
  return (
    <Section title={t("catalog.item.in_packs")}>
      {item.packs.length ? (
        <ul className="flex flex-col gap-1.5">
          {item.packs.map((p) => (
            <li key={p.id} className="flex min-h-11 items-center gap-2 rounded-md border border-border px-3">
              <Link
                to="/$slug/catalog/packs/$packId"
                params={{ slug, packId: p.id }}
                className="min-w-0 flex-1 truncate font-medium hover:underline"
              >
                {p.name}
              </Link>
              <span className="text-sm text-muted-foreground">
                {t("catalog.item.pack_quantity", { count: p.quantity })}
              </span>
              {p.status === "archived" ? (
                <Badge variant="danger">{t("catalog.status.archived")}</Badge>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("catalog.item.in_no_packs")}</p>
      )}
    </Section>
  );
}
