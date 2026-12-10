import { ApiError } from "@/api/client";

import type { Image } from "./api";
import { draftKey, ownerKey, UPLOAD_ERRORS, UploadStore, type Owner, type UploadDeps } from "./uploads";

const owner: Owner = { slug: "alfa", kind: "items", id: "item-1" };
const KEY = ownerKey(owner);
const file = (name = "foto.jpg", size = 1000, type = "image/jpeg") =>
  new File([new Uint8Array(size)], name, { type });

/** Promesa que el test resuelve o rechaza a mano. */
interface Deferred {
  promise: Promise<void>;
  resolve: () => void;
  reject: (e: unknown) => void;
}
function deferred(): Deferred {
  let resolve!: () => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

function setup(overrides: Partial<UploadDeps> = {}) {
  let n = 0;
  const puts: { progress: (p: number) => void; done: Deferred }[] = [];
  const deps: UploadDeps = {
    request: vi.fn(async () => ({
      image_id: `img-${++n}`,
      upload_url: `https://bucket.test/${n}`,
      headers: { "Content-Type": "image/jpeg" },
      expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
    })),
    put: vi.fn((_url, _file, _headers, onProgress) => {
      const done = deferred();
      puts.push({ progress: onProgress, done });
      return done.promise;
    }),
    complete: vi.fn(async () => ({ status: "processing" }) as Image),
    discard: vi.fn(async () => undefined),
    onDone: vi.fn(),
    ...overrides,
  };
  const store = new UploadStore(deps);
  const phases = () => store.list(KEY).map((u) => u.phase);
  return { store, deps, puts, phases };
}

describe("máquina de estados de la subida", () => {
  it("pedir URL → PUT con progreso → complete → done (y refresca)", async () => {
    const { store, deps, puts, phases } = setup();
    store.add(KEY, owner, [file()]);
    expect(phases()).toEqual(["requesting"]);
    await flush();
    expect(phases()).toEqual(["uploading"]);
    expect(deps.request).toHaveBeenCalledWith(owner, {
      filename: "foto.jpg",
      content_type: "image/jpeg",
      size_bytes: 1000,
    });
    puts[0]!.progress(0.45);
    expect(store.list(KEY)[0]!.progress).toBe(0.45);
    puts[0]!.done.resolve();
    await flush();
    expect(phases()).toEqual(["done"]);
    expect(deps.complete).toHaveBeenCalledWith(owner, "img-1");
    expect(deps.onDone).toHaveBeenCalledWith(owner);
    // Cuando la foto aparece en la lista del servidor, la entrada local se va.
    store.settle(KEY, ["img-1"]);
    expect(phases()).toEqual([]);
  });

  it("error en el PUT → reintentar con la misma URL (vigente) y terminar", async () => {
    const { store, deps, puts, phases } = setup();
    store.add(KEY, owner, [file()]);
    await flush();
    puts[0]!.done.reject(new Error("network"));
    await flush();
    const [u] = store.list(KEY);
    expect(u!.phase).toBe("error");
    expect(u!.error).toEqual({ code: UPLOAD_ERRORS.put, message: "", retryable: true });
    store.retry(u!.id);
    await flush();
    expect(phases()).toEqual(["uploading"]);
    expect(deps.request).toHaveBeenCalledTimes(1); // no pide otra URL
    puts[1]!.done.resolve();
    await flush();
    expect(phases()).toEqual(["done"]);
  });

  it("URL vencida al reintentar: borra la foto pendiente y pide otra", async () => {
    let now = Date.now();
    const { store, deps, puts } = setup({ now: () => now });
    store.add(KEY, owner, [file()]);
    await flush();
    puts[0]!.done.reject(new Error("network"));
    await flush();
    now += 20 * 60_000;
    store.retry(store.list(KEY)[0]!.id);
    await flush();
    expect(deps.discard).toHaveBeenCalledWith(owner, "img-1");
    expect(deps.request).toHaveBeenCalledTimes(2);
    expect(store.list(KEY)[0]!.imageId).toBe("img-2");
  });

  it("error de la API al confirmar: reintenta solo el complete", async () => {
    const complete = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(503, "catalog.images_unavailable", "No disponible por ahora."))
      .mockResolvedValueOnce({ status: "processing" });
    const { store, deps, puts, phases } = setup({ complete });
    store.add(KEY, owner, [file()]);
    await flush();
    puts[0]!.done.resolve();
    await flush();
    expect(store.list(KEY)[0]!.error).toEqual({
      code: "catalog.images_unavailable",
      message: "No disponible por ahora.",
      retryable: true,
    });
    store.retry(store.list(KEY)[0]!.id);
    await flush();
    expect(phases()).toEqual(["done"]);
    expect(deps.put).toHaveBeenCalledTimes(1);
  });

  it("tipo y tamaño se validan antes de pedir la URL; el tope de 20 también", async () => {
    const { store, deps, phases } = setup();
    store.add(KEY, owner, [file("doc.pdf", 10, "application/pdf"), file("enorme.jpg", 16 * 1024 * 1024)], 20);
    expect(store.list(KEY).map((u) => u.error?.code)).toEqual([UPLOAD_ERRORS.type, UPLOAD_ERRORS.tooBig]);
    expect(store.list(KEY).every((u) => u.error?.retryable === false)).toBe(true);
    store.add(KEY, owner, [file("a.jpg"), file("b.jpg")], 1);
    expect(phases().slice(2)).toEqual(["requesting", "error"]);
    expect(store.list(KEY)[3]!.error?.code).toBe(UPLOAD_ERRORS.limit);
    await flush();
    expect(deps.request).toHaveBeenCalledTimes(1);
  });

  it("HEIC sin tipo del navegador: se reconoce por la extensión", () => {
    const { store } = setup();
    store.add(KEY, owner, [file("IMG_0001.HEIC", 1000, "")]);
    expect(store.list(KEY)[0]!.contentType).toBe("image/heic");
  });

  it("hasta 3 en paralelo", async () => {
    const { store, phases } = setup();
    store.add(KEY, owner, [file("1.jpg"), file("2.jpg"), file("3.jpg"), file("4.jpg")]);
    await flush();
    expect(phases()).toEqual(["uploading", "uploading", "uploading", "queued"]);
  });

  it("elemento nuevo: esperan hasta el primer guardado y después suben con el id nuevo", async () => {
    const { store, deps } = setup();
    const draft = draftKey("alfa", "items");
    store.add(draft, null, [file()]);
    await flush();
    expect(store.list(draft).map((u) => u.phase)).toEqual(["waiting"]);
    expect(deps.request).not.toHaveBeenCalled();
    store.assign(draft, owner);
    expect(store.list(draft)).toEqual([]);
    await flush();
    expect(store.list(KEY).map((u) => u.phase)).toEqual(["uploading"]);
    expect(deps.request).toHaveBeenCalledWith(owner, expect.anything());
  });

  it("quitar una subida en curso la cancela y borra la foto pendiente", async () => {
    const { store, deps, puts } = setup();
    store.add(KEY, owner, [file()]);
    await flush();
    store.remove(store.list(KEY)[0]!.id);
    puts[0]!.done.reject(new Error("aborted"));
    await flush();
    expect(store.list(KEY)).toEqual([]);
    expect(deps.discard).toHaveBeenCalledWith(owner, "img-1");
  });
});
