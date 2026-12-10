/**
 * Subida de fotos (flujo de la C2), por foto:
 *
 *   waiting ─(se guardó el elemento)→ queued → requesting → uploading (con %) → completing → done
 *                                        ↑           │            │               │
 *                                        └── retry ── error ←──────┴───────────────┘
 *
 * - `requesting`: POST .../images (la API valida tipo, tamaño y tope; devuelve la URL firmada).
 * - `uploading`: PUT directo al bucket con progreso (XMLHttpRequest: fetch no da progreso de subida).
 * - `completing`: POST .../complete. Después la foto queda `processing` en el servidor y la
 *   pantalla sigue su estado con GET .../images (polling); la entrada local se descarta cuando la
 *   foto aparece en esa lista.
 * - Antes de pedir la URL se valida en el cliente el tipo y los 15 MB.
 * - Hasta 3 subidas en paralelo; el resto espera en `queued`.
 * - En un elemento o pack nuevo las fotos esperan (`waiting`) hasta el primer guardado: `assign`
 *   las pasa al id nuevo y arrancan.
 *
 * Vive fuera de React (un store por console, en el layout del catálogo): si Lari cambia de
 * pantalla dentro del catálogo, las subidas siguen. Las dependencias (API y PUT) se inyectan, así
 * los tests las reemplazan.
 */
import { isApiError, NETWORK_ERROR } from "@/api/client";

import type { Image, OwnerKind } from "./api";

export const MAX_BYTES = 15 * 1024 * 1024;
export const MAX_IMAGES = 20;
export const CONCURRENCY = 3;
export const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"] as const;
const EXT_TYPES: Record<string, string> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  heic: "image/heic",
  heif: "image/heif",
};

/** Códigos propios de la subida (el texto lo pone la pantalla: catalog.upload.error.*). */
export const UPLOAD_ERRORS = {
  type: "web.image_type",
  tooBig: "web.image_too_big",
  limit: "web.images_limit",
  put: "web.upload_failed",
} as const;

export interface Owner {
  slug: string;
  kind: OwnerKind;
  id: string;
}

export type UploadPhase = "waiting" | "queued" | "requesting" | "uploading" | "completing" | "done" | "error";

export interface UploadError {
  code: string;
  /** Mensaje ya localizado de la API; vacío = la pantalla lo arma con `code`. */
  message: string;
  retryable: boolean;
}

export interface Upload {
  id: string;
  ownerKey: string;
  name: string;
  size: number;
  contentType: string;
  phase: UploadPhase;
  progress: number; // 0..1, solo en uploading
  imageId?: string;
  error?: UploadError;
  /** Para "Reintentar": desde qué paso. */
  failedAt?: "request" | "put" | "complete";
  /** Vista previa local (URL.createObjectURL), mientras sube. */
  preview?: string;
}

export interface Signed {
  image_id: string;
  upload_url: string;
  headers: Record<string, string>;
  expires_at: string;
}

export interface UploadDeps {
  request(
    owner: Owner,
    body: { filename: string; content_type: string; size_bytes: number },
  ): Promise<Signed>;
  put(
    url: string,
    file: Blob,
    headers: Record<string, string>,
    onProgress: (p: number) => void,
    signal: AbortSignal,
  ): Promise<void>;
  complete(owner: Owner, imageId: string): Promise<Image>;
  /** Borra una foto que quedó `pending` (al descartar o al reintentar con otra URL). */
  discard(owner: Owner, imageId: string): Promise<unknown>;
  /** Una foto terminó de subirse: refrescar la lista del servidor. */
  onDone(owner: Owner): void;
  now?: () => number;
  preview?: (file: Blob) => string | undefined;
  revoke?: (url: string) => void;
}

export const ownerKey = (o: Pick<Owner, "slug" | "kind" | "id">) => `${o.slug}:${o.kind}:${o.id}`;
export const draftKey = (slug: string, kind: OwnerKind) => `${slug}:${kind}:draft`;

/** Tipo de la foto: el del navegador o, si no lo trae (HEIC en algunos), por la extensión. */
export function fileContentType(file: { name: string; type: string }): string {
  const type = file.type.toLowerCase();
  if (type) return type === "image/jpg" ? "image/jpeg" : type;
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  return EXT_TYPES[ext] ?? "";
}

/** Validación del cliente antes de pedir la URL. */
export function validateFile(file: { name: string; type: string; size: number }): UploadError | null {
  if (!(ACCEPTED_TYPES as readonly string[]).includes(fileContentType(file))) {
    return { code: UPLOAD_ERRORS.type, message: "", retryable: false };
  }
  if (file.size > MAX_BYTES) return { code: UPLOAD_ERRORS.tooBig, message: "", retryable: false };
  if (file.size <= 0) return { code: UPLOAD_ERRORS.type, message: "", retryable: false };
  return null;
}

/** Los errores 409 de "volvé a subir" se reintentan desde el PUT, no solo el complete. */
const REUPLOAD = new Set(["catalog.image_upload_missing", "catalog.image_upload_mismatch"]);

interface Entry {
  upload: Upload;
  file: File;
  owner: Owner | null;
  signed?: Signed;
  abort?: AbortController;
}

let seq = 0;

export class UploadStore {
  private entries = new Map<string, Entry>();
  private listeners = new Set<() => void>();
  private snapshot = new Map<string, Upload[]>();
  private readonly empty: Upload[] = [];

  constructor(
    private deps: UploadDeps,
    private concurrency = CONCURRENCY,
  ) {}

  // ---------------------------------------------------------------- lectura (React)

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  /** Subidas de un dueño, en el orden en que se agregaron (referencia estable si no cambió nada). */
  list = (key: string): Upload[] => this.snapshot.get(key) ?? this.empty;

  private emit() {
    const byKey = new Map<string, Upload[]>();
    for (const e of this.entries.values()) {
      const arr = byKey.get(e.upload.ownerKey) ?? [];
      arr.push(e.upload);
      byKey.set(e.upload.ownerKey, arr);
    }
    // Mantener la referencia de las listas que no cambiaron (useSyncExternalStore).
    const next = new Map<string, Upload[]>();
    for (const [k, arr] of byKey) {
      const prev = this.snapshot.get(k);
      next.set(k, prev && prev.length === arr.length && prev.every((u, i) => u === arr[i]) ? prev : arr);
    }
    this.snapshot = next;
    for (const fn of this.listeners) fn();
  }

  private set(id: string, patch: Partial<Upload>) {
    const e = this.entries.get(id);
    if (!e) return;
    e.upload = { ...e.upload, ...patch };
    this.emit();
  }

  // ---------------------------------------------------------------------- acciones

  /**
   * Agrega fotos. `owner` null = elemento nuevo sin guardar (quedan `waiting` bajo `key`).
   * `room`: cuántas fotos más entran (20 menos las que ya hay); las que sobran quedan con error.
   */
  add(key: string, owner: Owner | null, files: File[], room = MAX_IMAGES) {
    let left = room - this.active(key);
    for (const file of files) {
      const id = `up-${++seq}`;
      const invalid = validateFile(file);
      const full = !invalid && left <= 0;
      if (!invalid && !full) left--;
      const upload: Upload = {
        id,
        ownerKey: key,
        name: file.name,
        size: file.size,
        contentType: fileContentType(file),
        phase: invalid || full ? "error" : owner ? "queued" : "waiting",
        progress: 0,
        error: invalid ?? (full ? { code: UPLOAD_ERRORS.limit, message: "", retryable: false } : undefined),
        preview: invalid ? undefined : this.deps.preview?.(file),
      };
      this.entries.set(id, { upload, file, owner });
    }
    this.emit();
    this.pump();
  }

  /** El elemento nuevo se guardó: sus fotos pasan al id real y arrancan. */
  assign(fromKey: string, owner: Owner) {
    const key = ownerKey(owner);
    for (const e of this.entries.values()) {
      if (e.upload.ownerKey !== fromKey) continue;
      e.owner = owner;
      e.upload = {
        ...e.upload,
        ownerKey: key,
        phase: e.upload.phase === "waiting" ? "queued" : e.upload.phase,
      };
    }
    this.emit();
    this.pump();
  }

  retry(id: string) {
    const e = this.entries.get(id);
    if (!e || e.upload.phase !== "error" || !e.upload.error?.retryable) return;
    this.set(id, { phase: "queued", error: undefined, progress: 0 });
    this.pump();
  }

  /** Quita una subida (cancela si está en curso y borra la foto `pending` del servidor). */
  remove(id: string) {
    const e = this.entries.get(id);
    if (!e) return;
    e.abort?.abort();
    if (e.owner && e.upload.imageId && e.upload.phase !== "done") {
      void this.deps.discard(e.owner, e.upload.imageId).catch(() => {});
    }
    if (e.upload.preview) this.deps.revoke?.(e.upload.preview);
    this.entries.delete(id);
    this.emit();
    this.pump();
  }

  /** Descarta las `done` que ya aparecen en la lista del servidor. */
  settle(key: string, serverIds: Iterable<string>) {
    const ids = new Set(serverIds);
    let changed = false;
    for (const [id, e] of this.entries) {
      if (
        e.upload.ownerKey === key &&
        e.upload.phase === "done" &&
        e.upload.imageId &&
        ids.has(e.upload.imageId)
      ) {
        if (e.upload.preview) this.deps.revoke?.(e.upload.preview);
        this.entries.delete(id);
        changed = true;
      }
    }
    if (changed) this.emit();
  }

  /** Olvida las fotos de un borrador que no se llegó a guardar. */
  clear(key: string) {
    for (const [id, e] of this.entries) if (e.upload.ownerKey === key && !e.owner) this.entries.delete(id);
    this.emit();
  }

  /** Subidas que ocupan lugar (todas menos las con error). */
  active(key: string): number {
    let n = 0;
    for (const e of this.entries.values()) {
      if (e.upload.ownerKey === key && e.upload.phase !== "error" && e.upload.phase !== "done") n++;
    }
    return n;
  }

  // ------------------------------------------------------------------- el motor

  private running(): number {
    let n = 0;
    for (const e of this.entries.values()) {
      if (["requesting", "uploading", "completing"].includes(e.upload.phase)) n++;
    }
    return n;
  }

  private pump() {
    let free = this.concurrency - this.running();
    for (const e of this.entries.values()) {
      if (free <= 0) break;
      if (e.upload.phase === "queued" && e.owner) {
        free--;
        void this.run(e);
      }
    }
  }

  private async run(e: Entry) {
    const id = e.upload.id;
    const owner = e.owner;
    if (!owner) return;
    const now = this.deps.now ?? Date.now;
    const step = e.upload.failedAt;
    const code = e.upload.error?.code;
    try {
      // Reintento de solo el complete (error de red o del servidor, el archivo ya está arriba).
      const onlyComplete = step === "complete" && e.upload.imageId && !REUPLOAD.has(code ?? "");
      if (!onlyComplete) {
        const urlValid = e.signed && new Date(e.signed.expires_at).getTime() - now() > 60_000;
        if (!urlValid) {
          if (e.upload.imageId) {
            // La foto `pending` anterior no sirve más (sin URL vigente): se borra y se pide otra.
            void this.deps.discard(owner, e.upload.imageId).catch(() => {});
          }
          this.set(id, { phase: "requesting", failedAt: undefined, imageId: undefined });
          e.signed = await this.deps.request(owner, {
            filename: e.upload.name,
            content_type: e.upload.contentType,
            size_bytes: e.upload.size,
          });
          if (!this.entries.has(id)) return;
          this.set(id, { imageId: e.signed.image_id });
        }
        const signed = e.signed;
        if (!signed) return;
        this.set(id, { phase: "uploading", progress: 0 });
        e.abort = new AbortController();
        try {
          await this.deps.put(
            signed.upload_url,
            e.file,
            signed.headers,
            (p) => this.set(id, { progress: Math.max(0, Math.min(1, p)) }),
            e.abort.signal,
          );
        } catch (err) {
          if (e.abort.signal.aborted) return;
          throw Object.assign(new Error("put"), { step: "put" as const, cause: err });
        }
        if (!this.entries.has(id)) return;
      }
      this.set(id, { phase: "completing", progress: 1 });
      const imageId = e.upload.imageId;
      if (!imageId) return;
      try {
        await this.deps.complete(owner, imageId);
      } catch (err) {
        throw Object.assign(new Error("complete"), { step: "complete" as const, cause: err });
      }
      if (!this.entries.has(id)) return;
      this.set(id, { phase: "done", failedAt: undefined });
      this.deps.onDone(owner);
    } catch (raw) {
      if (!this.entries.has(id)) return;
      const err = raw as { step?: "put" | "complete"; cause?: unknown };
      const cause = err.step ? err.cause : raw;
      this.set(id, {
        phase: "error",
        failedAt: err.step ?? "request",
        error: toUploadError(cause, err.step),
      });
    } finally {
      e.abort = undefined;
      this.pump();
    }
  }
}

function toUploadError(err: unknown, step?: "put" | "complete"): UploadError {
  if (isApiError(err)) {
    // Los que no se arreglan reintentando: tipo, tamaño o tope.
    const final = [
      "catalog.image_type_not_allowed",
      "catalog.image_too_big",
      "catalog.images_limit",
      "auth.forbidden",
    ].includes(err.code);
    return { code: err.code, message: err.message, retryable: !final };
  }
  if (step === "put") return { code: UPLOAD_ERRORS.put, message: "", retryable: true };
  return { code: NETWORK_ERROR, message: "", retryable: true };
}

/** PUT al bucket con progreso (XMLHttpRequest). */
export function xhrPut(
  url: string,
  file: Blob,
  headers: Record<string, string>,
  onProgress: (p: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) onProgress(ev.loaded / ev.total);
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`PUT ${xhr.status}`));
    xhr.onerror = () => reject(new Error("PUT network"));
    xhr.onabort = () => reject(new Error("PUT aborted"));
    signal.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(file);
  });
}
