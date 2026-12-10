import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { cat, makeImage, makeItem, makeTag, installCatalogApi } from "@/test/catalog";
import { renderApp, screen, tr } from "@/test/render";
import { addTenant, addUser, callsTo, db, server, signIn } from "@/test/server";

import { ImagesSection } from "./ImagesSection";
import { UploadsProvider } from "./UploadsProvider";

const as = (role: string) => {
  addTenant("alfa", "Alfa Eventos");
  addUser("yo@x.test", { tenants: { alfa: role } });
  signIn("yo@x.test");
  installCatalogApi();
};

const plural = (key: string, count: number) =>
  tr(`${key}_${count === 1 ? "one" : "other"}` as never, { count: String(count) });

describe("etiquetas (chips)", () => {
  it("lo escrito que ya existe normalizado usa la existente; si no, ofrece crearla", async () => {
    as("owner");
    makeTag("color", "Rosa", 5);
    const { user, location } = renderApp("/alfa/catalog/items/new");
    await user.type(await screen.findByLabelText(tr("catalog.item.name")), "Esfera");
    await user.type(screen.getByLabelText(tr("catalog.item.rental_price")), "12,5");

    const colors = screen.getByRole("combobox", { name: tr("catalog.tags.kind.color") });
    await user.type(colors, "rósa");
    // La sugerencia de la API es la existente (no aparece "Crear")
    expect(await screen.findByRole("option", { name: /Rosa/ })).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: tr("catalog.tags.create", { name: "rósa" }) }),
    ).not.toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(
      screen.getByRole("button", { name: tr("catalog.tags.remove", { name: "Rosa" }) }),
    ).toBeInTheDocument();

    await user.type(colors, "Dorado");
    expect(
      await screen.findByRole("option", { name: tr("catalog.tags.create", { name: "Dorado" }) }),
    ).toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(
      screen.getByRole("button", { name: tr("catalog.tags.remove", { name: "Dorado" }) }),
    ).toBeInTheDocument();
    // Repetida (otra forma de escribirla): no se agrega dos veces
    await user.type(colors, "ROSA{Enter}");
    expect(screen.getAllByRole("button", { name: /^Quitar Rosa$/ })).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: tr("catalog.item.create") }));
    await waitFor(() => expect(location()).toMatch(/^\/alfa\/catalog\/items\/[0-9a-f-]{36}$/));
    const body = callsTo("POST", "/api/tenants/alfa/catalog/items")[0]!.body as Record<string, unknown>;
    expect(body.rental_price).toBe("12.50");
    expect(body.tags).toEqual({ colors: ["Rosa", "Dorado"], styles: [], themes: [], tags: [] });
  });
});

describe("listado: filtros ↔ URL", () => {
  it("la URL arma la búsqueda; escribir y quitar filtros la actualiza", async () => {
    as("owner");
    makeItem("Esfera rosa", { status: "archived" });
    makeItem("Arco dorado", { status: "archived" });
    const { user, location } = renderApp("/alfa/catalog?q=esfera&status=archived");
    expect(await screen.findByText("Esfera rosa")).toBeInTheDocument();
    expect(screen.queryByText("Arco dorado")).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: tr("catalog.items.search") })).toHaveValue("esfera");
    const get = db.calls.filter((c) => c.method === "GET" && c.path === "/api/tenants/alfa/catalog/items");
    expect(get.length).toBeGreaterThan(0);

    // Escribir: la URL cambia (con debounce) y vuelve a la primera página
    const search = screen.getByRole("searchbox", { name: tr("catalog.items.search") });
    await user.clear(search);
    await user.type(search, "arco");
    await waitFor(() => expect(location()).toBe("/alfa/catalog?q=arco&status=archived"));
    expect(await screen.findByText("Arco dorado")).toBeInTheDocument();

    // Quitar el chip de estado
    await user.click(
      screen.getByRole("button", {
        name: tr("catalog.filters.remove", { name: tr("catalog.filters.status_archived") }),
      }),
    );
    await waitFor(() => expect(location()).toBe("/alfa/catalog?q=arco"));
    expect(await screen.findByText(tr("catalog.items.no_results"))).toBeInTheDocument();

    // Limpiar filtros → URL limpia
    await user.click(screen.getAllByRole("link", { name: tr("catalog.filters.clear") })[0]!);
    await waitFor(() => expect(location()).toBe("/alfa/catalog"));
  });

  it("orden en la URL (y la página: carga las que diga)", async () => {
    as("owner");
    for (let i = 0; i < 45; i++) makeItem(`Elemento ${String(i).padStart(2, "0")}`);
    const { user, location } = renderApp("/alfa/catalog?page=2");
    expect(await screen.findByText("Elemento 44")).toBeInTheDocument(); // 40 + 5: cargó las 2 páginas
    await user.selectOptions(screen.getByLabelText(tr("catalog.sort.label")), "-rental_price");
    await waitFor(() => expect(location()).toBe("/alfa/catalog?sort=-rental_price"));
  });
});

describe("edición en lote", () => {
  it("seleccionar la página, cambiar la categoría con confirmación, aviso y refresco", async () => {
    as("manager");
    const items = [makeItem("Uno"), makeItem("Dos"), makeItem("Tres")];
    const { user } = renderApp("/alfa/catalog");
    await screen.findByText("Uno");
    await user.click(screen.getByRole("button", { name: tr("catalog.bulk.select") }));
    await user.click(screen.getByLabelText(plural("catalog.bulk.select_page", 3)));
    const bar = screen.getByRole("region", { name: tr("catalog.bulk.bar") });
    expect(within(bar).getByText(plural("catalog.bulk.selected", 3))).toBeInTheDocument();

    // Desmarcar uno
    await user.click(screen.getByLabelText(tr("catalog.bulk.select_item", { name: "Dos" })));
    expect(within(bar).getByText(plural("catalog.bulk.selected", 2))).toBeInTheDocument();

    await user.click(within(bar).getByRole("button", { name: tr("catalog.bulk.action.category") }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(plural("catalog.bulk.title.category", 2))).toBeInTheDocument();
    const listCalls = () => callsTo("GET", "/api/tenants/alfa/catalog/items").length;
    const before = listCalls();
    await user.click(within(dialog).getByRole("button", { name: plural("catalog.bulk.apply", 2) }));

    expect(await screen.findByText(plural("catalog.bulk.done", 2))).toBeInTheDocument();
    expect(callsTo("PATCH", "/api/tenants/alfa/catalog/items/bulk")[0]!.body).toEqual({
      item_ids: [items[0]!.id, items[2]!.id],
      set: { category_id: null },
    });
    await waitFor(() => expect(listCalls()).toBeGreaterThan(before));
    expect(screen.queryByRole("region", { name: tr("catalog.bulk.bar") })).not.toBeInTheDocument();
  });

  it("archivar en lote pide confirmación con la cantidad", async () => {
    as("owner");
    makeItem("Uno");
    const { user } = renderApp("/alfa/catalog");
    await screen.findByText("Uno");
    await user.click(screen.getByRole("button", { name: tr("catalog.bulk.select") }));
    await user.click(screen.getByLabelText(tr("catalog.bulk.select_item", { name: "Uno" })));
    await user.click(screen.getByRole("button", { name: tr("catalog.bulk.action.archive") }));
    expect(
      await screen.findByRole("heading", { name: plural("catalog.bulk.title.archive", 1) }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: tr("common.cancel") }));
    expect(callsTo("PATCH", "/api/tenants/alfa/catalog/items/bulk")).toHaveLength(0);
  });
});

describe("modo lectura (seller)", () => {
  it("ve el catálogo sin botones de crear, editar ni seleccionar", async () => {
    as("seller");
    const item = makeItem("Esfera rosa");
    const { user } = renderApp("/alfa/catalog");
    expect(await screen.findByText("Esfera rosa")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: tr("catalog.items.new") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("catalog.bulk.select") })).not.toBeInTheDocument();

    await user.click(screen.getByText("Esfera rosa"));
    expect(await screen.findByRole("heading", { name: "Esfera rosa" })).toBeInTheDocument();
    expect(screen.getByLabelText(tr("catalog.item.name"))).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: tr("common.save") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("catalog.images.add") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("catalog.item.actions") })).not.toBeInTheDocument();
    expect(item.id).toBeTruthy();
  });

  it("si entra a /new, vuelve al listado", async () => {
    as("logistics");
    const { location } = renderApp("/alfa/catalog/items/new");
    await waitFor(() => expect(location()).toBe("/alfa/catalog"));
    const packs = renderApp("/alfa/catalog/packs/new");
    await waitFor(() => expect(packs.location()).toBe("/alfa/catalog/packs"));
  });
});

describe("fotos: subida y polling", () => {
  it("progreso del PUT, error con reintento, y polling hasta que queda lista", async () => {
    as("owner");
    const item = makeItem("Arco");
    const images = () => cat.images.get(item.id) ?? [];
    let n = 0;
    server.use(
      http.post("*/api/tenants/:slug/catalog/items/:id/images", async () =>
        HttpResponse.json(
          {
            image_id: `img-${++n}`,
            upload_url: `https://bucket.test/${n}`,
            headers: { "Content-Type": "image/jpeg" },
            expires_at: new Date(Date.now() + 900_000).toISOString(),
          },
          { status: 201 },
        ),
      ),
      http.post("*/api/tenants/:slug/catalog/items/:id/images/:imageId/complete", ({ params }) => {
        const img = makeImage("processing", { id: String(params.imageId) });
        cat.images.set(item.id, [img]);
        return HttpResponse.json(img);
      }),
    );
    // PUT falso: el test maneja el progreso y el resultado.
    const puts: { progress: (p: number) => void; resolve: () => void; reject: (e: Error) => void }[] = [];
    const put = vi.fn(
      (_u: string, _f: Blob, _h: Record<string, string>, onProgress: (p: number) => void) =>
        new Promise<void>((resolve, reject) => puts.push({ progress: onProgress, resolve, reject })),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <UploadsProvider deps={{ put, preview: () => undefined }}>
          <ImagesSection slug="alfa" kind="items" ownerId={item.id} draft="x" canEdit pollMs={30} />
        </UploadsProvider>
      </QueryClientProvider>,
    );
    const input = document.querySelector<HTMLInputElement>("input[type=file]")!;
    await user.upload(input, new File([new Uint8Array(500)], "arco.jpg", { type: "image/jpeg" }));

    // Subiendo, con porcentaje
    await waitFor(() => expect(puts).toHaveLength(1));
    act(() => puts[0]!.progress(0.4));
    const bar = await screen.findByRole("progressbar", {
      name: tr("catalog.upload.progress", { name: "arco.jpg" }),
    });
    expect(bar).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByText(tr("catalog.upload.uploading", { pct: "40" }))).toBeInTheDocument();

    // Se corta: error y reintentar (misma URL, vigente)
    act(() => puts[0]!.reject(new Error("network")));
    expect(await screen.findByText(tr("catalog.upload.error.put"))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: tr("catalog.upload.retry", { name: "arco.jpg" }) }));
    await waitFor(() => expect(puts).toHaveLength(2));
    expect(callsTo("POST", `/api/tenants/alfa/catalog/items/${item.id}/images`)).toHaveLength(1);
    act(() => puts[1]!.resolve());

    // Confirmada: procesando en el servidor; el polling la ve pasar a lista
    await waitFor(() =>
      expect(document.querySelector("[data-testid=photo-tile]")).toHaveAttribute("data-status", "processing"),
    );
    expect(screen.queryByTestId("upload-tile")).not.toBeInTheDocument();
    const polls = callsTo("GET", `/api/tenants/alfa/catalog/items/${item.id}/images`).length;
    cat.images.set(item.id, [makeImage("ready", { id: images()[0]!.id, is_cover: true })]);
    await waitFor(() =>
      expect(document.querySelector("[data-testid=photo-tile]")).toHaveAttribute("data-status", "ready"),
    );
    expect(callsTo("GET", `/api/tenants/alfa/catalog/items/${item.id}/images`).length).toBeGreaterThan(polls);
    expect(screen.getByText(tr("catalog.images.cover"))).toBeInTheDocument();

    // Lista: deja de consultar
    const settled = callsTo("GET", `/api/tenants/alfa/catalog/items/${item.id}/images`).length;
    await new Promise((r) => setTimeout(r, 150));
    expect(callsTo("GET", `/api/tenants/alfa/catalog/items/${item.id}/images`).length).toBe(settled);
  });

  it("valida tipo y tamaño en el cliente, sin pedir URL", async () => {
    as("owner");
    const item = makeItem("Arco");
    const qc = new QueryClient();
    const user = userEvent.setup({ applyAccept: false });
    render(
      <QueryClientProvider client={qc}>
        <UploadsProvider deps={{ preview: () => undefined }}>
          <ImagesSection slug="alfa" kind="items" ownerId={item.id} draft="x" canEdit />
        </UploadsProvider>
      </QueryClientProvider>,
    );
    const input = document.querySelector<HTMLInputElement>("input[type=file]")!;
    await user.upload(input, [
      new File(["%PDF"], "presupuesto.pdf", { type: "application/pdf" }),
      new File([new Uint8Array(16 * 1024 * 1024)], "enorme.jpg", { type: "image/jpeg" }),
    ]);
    expect(await screen.findByText(tr("catalog.upload.error.type"))).toBeInTheDocument();
    expect(screen.getByText(tr("catalog.upload.error.too_big"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Reintentar/ })).not.toBeInTheDocument();
    expect(callsTo("POST", `/api/tenants/alfa/catalog/items/${item.id}/images`)).toHaveLength(0);
  });
});
