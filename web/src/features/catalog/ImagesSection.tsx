import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  arrayMove,
  rectSortingStrategy,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GripVertical, ImagePlus, Loader2, Pencil, RotateCw, Star, Trash2, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type DragEvent } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import { NETWORK_ERROR } from "@/api/client";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import {
  catalogKeys,
  deleteImage,
  imagesQuery,
  invalidateCatalog,
  reorderImages,
  updateImage,
  type Image,
  type OwnerKind,
} from "./api";
import { Section } from "./FormBits";
import { ownerKey, MAX_IMAGES, UPLOAD_ERRORS, type Upload } from "./uploads";
import { useUploads, useUploadStore } from "./uploadsContext";

export const POLL_MS = 2000;
/** Hasta cuándo se consulta el estado de una foto en proceso (el worker reintenta con backoff). */
export const POLL_MAX_MS = 3 * 60_000;

const UPLOAD_ERROR_KEYS: Record<string, string> = {
  [UPLOAD_ERRORS.type]: "catalog.upload.error.type",
  [UPLOAD_ERRORS.tooBig]: "catalog.upload.error.too_big",
  [UPLOAD_ERRORS.limit]: "catalog.upload.error.limit",
  [UPLOAD_ERRORS.put]: "catalog.upload.error.put",
  [NETWORK_ERROR]: "errors.network",
};

const FAILED_KEYS = new Set([
  "catalog.image_invalid",
  "catalog.image_format_mismatch",
  "catalog.image_too_large",
  "catalog.image_processing_failed",
]);

/**
 * Fotos de un elemento o pack. `ownerId` null: todavía no se guardó; las fotos elegidas esperan
 * y se suben solas después del primer guardado (`draft`).
 */
export function ImagesSection({
  slug,
  kind,
  ownerId,
  draft,
  canEdit,
  pollMs = POLL_MS,
}: {
  slug: string;
  kind: OwnerKind;
  ownerId: string | null;
  draft: string;
  canEdit: boolean;
  pollMs?: number;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const store = useUploadStore();
  const key = ownerId ? ownerKey({ slug, kind, id: ownerId }) : draft;
  const uploads = useUploads(key);
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  // Polling mientras haya fotos procesando, hasta POLL_MAX_MS desde que la foto cambió de estado
  // (si el worker tarda más, queda el botón "Revisar de nuevo").
  const images = useQuery({
    ...imagesQuery(slug, kind, ownerId ?? ""),
    enabled: !!ownerId,
    refetchInterval: (query) => {
      const now = Date.now();
      const waiting = (query.state.data ?? []).filter(
        (i) => i.status === "processing" && now - Date.parse(i.updated_at) <= POLL_MAX_MS,
      );
      return waiting.length ? pollMs : false;
    },
  });
  const server = images.data ?? [];
  const visible = server.filter((i) => i.status !== "pending" || !uploads.some((u) => u.imageId === i.id));

  // Las subidas terminadas se descartan cuando la foto ya aparece en la lista del servidor.
  useEffect(() => {
    if (ownerId && images.data)
      store.settle(
        key,
        images.data.map((i) => i.id),
      );
  }, [images.data, key, ownerId, store]);

  const used = server.filter((i) => i.status !== "failed").length;
  const localActive = uploads.filter((u) => u.phase !== "error" && u.phase !== "done").length;
  const room = MAX_IMAGES - used;
  const full = used + localActive >= MAX_IMAGES;

  const addFiles = (files: FileList | File[] | null) => {
    if (!files || !canEdit) return;
    const list = [...files];
    if (!list.length) return;
    store.add(key, ownerId ? { slug, kind, id: ownerId } : null, list, room);
  };

  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: catalogKeys.images(slug, kind, ownerId ?? "") });
    await invalidateCatalog(qc, slug, [kind]);
  };

  const reorder = useMutation({
    mutationFn: (ids: string[]) => reorderImages(slug, kind, ownerId ?? "", ids),
    onMutate: (ids) => {
      const byId = new Map(server.map((i) => [i.id, i]));
      const next = ids.flatMap((id, position) => {
        const img = byId.get(id);
        return img ? [{ ...img, position }] : [];
      });
      qc.setQueryData<Image[]>(catalogKeys.images(slug, kind, ownerId ?? ""), next);
    },
    onSettled: refresh,
  });

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 200, tolerance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const onDragEnd = (e: DragEndEvent) => {
    const { active, over } = e;
    if (!over || active.id === over.id) return;
    const ids = visible.map((i) => i.id);
    const next = arrayMove(ids, ids.indexOf(String(active.id)), ids.indexOf(String(over.id)));
    // El orden incluye todas las fotos del servidor (las `pending` ocultas van al final).
    const hidden = server.filter((i) => !next.includes(i.id)).map((i) => i.id);
    reorder.mutate([...next, ...hidden]);
  };

  // Procesando hace más que el máximo (a la hora de la última consulta): se dejó de consultar.
  const stalled = server.some(
    (i) => i.status === "processing" && images.dataUpdatedAt - Date.parse(i.updated_at) > POLL_MAX_MS,
  );
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    addFiles(e.dataTransfer.files);
  };

  return (
    <Section
      id="photos"
      title={t("catalog.images.title")}
      description={canEdit ? t("catalog.images.description", { max: MAX_IMAGES }) : undefined}
      actions={
        stalled && !images.isFetching ? (
          <Button type="button" variant="ghost" size="sm" onClick={() => void images.refetch()}>
            <RotateCw aria-hidden />
            {t("catalog.images.check_again")}
          </Button>
        ) : null
      }
    >
      {canEdit ? (
        <div
          onDragOver={(e) => {
            if (e.dataTransfer.types.includes("Files")) {
              e.preventDefault();
              setDragOver(true);
            }
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
          data-testid="photo-dropzone"
          className={cn(
            "flex flex-col items-center gap-3 rounded-lg border-2 border-dashed p-5 text-center transition-colors",
            dragOver ? "border-primary bg-accent" : "border-border",
          )}
        >
          <ImagePlus className="size-8 text-muted-foreground" aria-hidden />
          <p className="text-sm text-muted-foreground">
            {ownerId ? t("catalog.images.drop") : t("catalog.images.drop_new")}
          </p>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept="image/*,.heic,.heif"
            multiple
            className="sr-only"
            tabIndex={-1}
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <Button type="button" onClick={() => inputRef.current?.click()} disabled={full}>
            <ImagePlus aria-hidden />
            {t("catalog.images.add")}
          </Button>
          {full ? (
            <p className="text-sm text-muted-foreground">{t("catalog.images.full", { max: MAX_IMAGES })}</p>
          ) : null}
        </div>
      ) : null}

      <ErrorMessage error={reorder.error} />
      {images.isError ? <ErrorMessage error={images.error} /> : null}

      {visible.length || uploads.length ? (
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={visible.map((i) => i.id)} strategy={rectSortingStrategy}>
            <ul
              className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4"
              aria-label={t("catalog.images.list")}
            >
              {visible.map((img) => (
                <ServerTile
                  key={img.id}
                  slug={slug}
                  kind={kind}
                  ownerId={ownerId ?? ""}
                  image={img}
                  canEdit={canEdit}
                  sortable={canEdit && visible.length > 1}
                  onChanged={refresh}
                />
              ))}
              {uploads.map((u) => (
                <UploadTile
                  key={u.id}
                  upload={u}
                  onRetry={() => store.retry(u.id)}
                  onRemove={() => store.remove(u.id)}
                />
              ))}
            </ul>
          </SortableContext>
        </DndContext>
      ) : !canEdit ? (
        <p className="text-sm text-muted-foreground">{t("catalog.images.none")}</p>
      ) : null}
      {canEdit && visible.length > 1 ? (
        <p className="text-xs text-muted-foreground">{t("catalog.images.reorder_hint")}</p>
      ) : null}
    </Section>
  );
}

function statusText(img: Image, t: TFunction): string | null {
  if (img.status === "processing") return t("catalog.images.processing");
  if (img.status === "pending") return t("catalog.images.pending");
  if (img.status === "failed") {
    return img.error_code && FAILED_KEYS.has(img.error_code)
      ? t(`catalog.images.failed.${img.error_code.replace("catalog.", "")}`)
      : t("catalog.images.failed.image_processing_failed");
  }
  return null;
}

function ServerTile({
  slug,
  kind,
  ownerId,
  image,
  canEdit,
  sortable,
  onChanged,
}: {
  slug: string;
  kind: OwnerKind;
  ownerId: string;
  image: Image;
  canEdit: boolean;
  sortable: boolean;
  onChanged: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: image.id,
    disabled: !sortable,
  });
  const [confirm, setConfirm] = useState(false);
  const [altOpen, setAltOpen] = useState(false);
  const [alt, setAlt] = useState(image.alt_text ?? "");
  const remove = useMutation({
    mutationFn: () => deleteImage(slug, kind, ownerId, image.id),
    onSuccess: async () => {
      setConfirm(false);
      await onChanged();
    },
  });
  const patch = useMutation({
    mutationFn: (body: { alt_text?: string | null; position?: number }) =>
      updateImage(slug, kind, ownerId, image.id, body),
    onSuccess: async () => {
      setAltOpen(false);
      await onChanged();
    },
  });
  const label = image.alt_text || image.original_filename || t("catalog.images.photo");
  const status = statusText(image, t);

  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn(
        "relative flex flex-col overflow-hidden rounded-lg border border-border bg-surface",
        isDragging && "z-10 shadow-lg ring-2 ring-primary",
      )}
      data-testid="photo-tile"
      data-status={image.status}
    >
      <div className="relative aspect-square bg-muted">
        {image.variants ? (
          <img
            src={image.variants.medium.url}
            alt={label}
            loading="lazy"
            width={image.variants.thumb.width}
            height={image.variants.thumb.height}
            className="absolute inset-0 size-full object-cover"
          />
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-3 text-center">
            {image.status === "processing" ? (
              <Loader2 className="size-6 animate-spin text-muted-foreground" aria-hidden />
            ) : null}
            <span
              className={cn("text-xs", image.status === "failed" ? "text-danger" : "text-muted-foreground")}
            >
              {status}
            </span>
          </div>
        )}
        {image.is_cover ? (
          <Badge variant="accent" className="absolute top-2 left-2 shadow-sm">
            {t("catalog.images.cover")}
          </Badge>
        ) : null}
        {sortable ? (
          <button
            type="button"
            {...attributes}
            {...listeners}
            aria-label={t("catalog.images.move", { name: label })}
            className="absolute top-1 right-1 flex size-11 touch-none items-center justify-center rounded-md bg-surface/90 text-foreground shadow-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <GripVertical className="size-5" aria-hidden />
          </button>
        ) : null}
      </div>
      {canEdit ? (
        <div className="flex items-center justify-end gap-0.5 p-1">
          {image.status === "ready" && !image.is_cover ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("catalog.images.make_cover", { name: label })}
              title={t("catalog.images.make_cover_short")}
              onClick={() => patch.mutate({ position: 0 })}
              disabled={patch.isPending}
            >
              <Star aria-hidden />
            </Button>
          ) : null}
          {image.status === "ready" ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("catalog.images.alt_edit", { name: label })}
              title={t("catalog.images.alt")}
              onClick={() => {
                setAlt(image.alt_text ?? "");
                setAltOpen(true);
              }}
            >
              <Pencil aria-hidden />
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("catalog.images.delete", { name: label })}
            title={t("catalog.images.delete_short")}
            onClick={() => setConfirm(true)}
          >
            <Trash2 aria-hidden />
          </Button>
        </div>
      ) : null}
      {patch.isError && !altOpen ? (
        <div className="p-1">
          <ErrorMessage error={patch.error} />
        </div>
      ) : null}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t("catalog.images.delete_title")}
        description={t("catalog.images.delete_description")}
        confirmLabel={t("catalog.images.delete_short")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
      />
      <ConfirmDialog
        open={altOpen}
        onOpenChange={setAltOpen}
        title={t("catalog.images.alt")}
        description={t("catalog.images.alt_description")}
        confirmLabel={t("common.save")}
        pending={patch.isPending}
        error={patch.error}
        onConfirm={() => patch.mutate({ alt_text: alt.trim() || null })}
      >
        <Field
          label={t("catalog.images.alt_label")}
          value={alt}
          maxLength={500}
          onChange={(e) => setAlt(e.target.value)}
        />
      </ConfirmDialog>
    </li>
  );
}

function UploadTile({
  upload,
  onRetry,
  onRemove,
}: {
  upload: Upload;
  onRetry: () => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const pct = Math.round(upload.progress * 100);
  const error = upload.error
    ? upload.error.message || t(UPLOAD_ERROR_KEYS[upload.error.code] ?? "errors.network")
    : null;
  const phaseText: Record<Upload["phase"], string> = {
    waiting: t("catalog.upload.waiting"),
    queued: t("catalog.upload.queued"),
    requesting: t("catalog.upload.requesting"),
    uploading: t("catalog.upload.uploading", { pct }),
    completing: t("catalog.upload.completing"),
    done: t("catalog.images.processing"),
    error: error ?? "",
  };
  return (
    <li
      className="relative flex flex-col overflow-hidden rounded-lg border border-border bg-surface"
      data-testid="upload-tile"
      data-phase={upload.phase}
    >
      <div className="relative aspect-square bg-muted">
        {upload.preview ? (
          <img src={upload.preview} alt="" className="absolute inset-0 size-full object-cover opacity-60" />
        ) : null}
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-3 text-center">
          {upload.phase !== "error" && upload.phase !== "waiting" ? (
            <Loader2 className="size-6 animate-spin text-foreground" aria-hidden />
          ) : null}
          <span
            className={cn(
              "rounded-sm bg-surface/90 px-1.5 py-0.5 text-xs",
              upload.phase === "error" ? "text-danger" : "text-foreground",
            )}
            role={upload.phase === "error" ? "alert" : undefined}
          >
            {phaseText[upload.phase]}
          </span>
        </div>
      </div>
      {upload.phase === "uploading" ? (
        <div
          role="progressbar"
          aria-label={t("catalog.upload.progress", { name: upload.name })}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-1.5 w-full bg-muted"
        >
          <div className="h-full bg-primary transition-[width]" style={{ width: `${pct}%` }} />
        </div>
      ) : null}
      <div className="flex items-center gap-1 p-1">
        <span className="min-w-0 flex-1 truncate px-1 text-xs text-muted-foreground" title={upload.name}>
          {upload.name}
        </span>
        {upload.phase === "error" && upload.error?.retryable ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("catalog.upload.retry", { name: upload.name })}
            onClick={onRetry}
          >
            <RotateCw aria-hidden />
          </Button>
        ) : null}
        {upload.phase !== "done" && upload.phase !== "completing" ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("catalog.upload.remove", { name: upload.name })}
            onClick={onRemove}
          >
            <X aria-hidden />
          </Button>
        ) : null}
      </div>
    </li>
  );
}
