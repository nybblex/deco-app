"""Fotos de items y packs por la API (storage en memoria; los trabajos corren en línea)."""

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest
from app.modules.catalog import image_jobs, images
from catalog_helpers import actions, admin, app_rw, set_ctx, world  # noqa: F401
from conftest import BACKEND
from images_helpers import heic, jpeg, media, png_rgba, upload  # noqa: F401

MIGRATION = BACKEND / "migrations" / "versions" / "0006_catalog_images.py"


def test_listas_de_la_migracion_coinciden_con_el_servicio():
    spec = importlib.util.spec_from_file_location("m0006", MIGRATION)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.IMAGE_STATUSES == images.IMAGE_STATUSES
    assert m.IMAGE_CONTENT_TYPES == images.CONTENT_TYPES


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


@pytest.fixture()
async def item(owner):
    return await owner.item("Esfera rosa")


async def _ready(owner, media, path: str, data: bytes, ct: str = "image/jpeg", **kw) -> dict:  # noqa: F811
    img = await upload(owner, path, data, ct, media, **kw)
    assert img["status"] == "processing"
    assert await media.run() == ["ready"]
    return img


# ------------------------------------------------------------------- flujo completo


async def test_subida_completa_y_lectura(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    up = await owner.post(f"{path}/images", {"filename": "esfera.jpg", "content_type": "image/jpeg", "size_bytes": 1})
    assert up["headers"] == {"Content-Type": "image/jpeg"}
    key = f"t/{world.ids['a']}/items/{item['id']}/{up['image_id']}/original"
    assert up["upload_url"].startswith(f"memory://{key}?put")
    expires = datetime.fromisoformat(up["expires_at"])
    assert timedelta(minutes=14) < expires - datetime.now(UTC) <= timedelta(minutes=15)

    # Pendiente: no aparece en el item, sí en la lista de fotos.
    assert (await owner.get(path))["images"] == []
    (pend,) = await owner.get(f"{path}/images")
    assert (pend["status"], pend["variants"], pend["is_cover"]) == ("pending", None, False)

    data = jpeg((3000, 2000))
    await owner.delete(f"{path}/images/{up['image_id']}")
    img = await upload(owner, path, data, media=media, filename="esfera.jpg")
    assert img["status"] == "processing" and img["original_filename"] == "esfera.jpg"
    assert await media.run() == ["ready"]

    d = await owner.get(path)
    (ready,) = d["images"]
    assert (ready["status"], ready["is_cover"], ready["width"], ready["height"]) == ("ready", True, 3000, 2000)
    v = ready["variants"]
    assert {n: (v[n]["width"], v[n]["height"]) for n in v} == {
        "thumb": (320, 213), "medium": (1024, 683), "large": (2048, 1365),
    }
    prefix = f"t/{world.ids['a']}/items/{item['id']}/{ready['id']}/"
    for n in v:
        assert v[n]["url"].startswith(f"memory://{prefix}{n}.webp?get")
        assert media.storage.objects[f"{prefix}{n}.webp"].content_type == "image/webp"
    assert d["cover"]["url"] == v["thumb"]["url"]

    # Listado: solo la portada en thumb.
    page = await owner.get("/items")
    assert page["items"][0]["cover"] == {
        "image_id": ready["id"], "alt_text": None, "url": v["thumb"]["url"], "width": 320, "height": 213,
        "urls_expire_at": ready["urls_expire_at"],
    }
    assert "images" not in page["items"][0]
    assert actions(world.pg)[-1] == "catalog.image_added"


async def test_urls_estables_dentro_de_la_hora(owner, item, media, monkeypatch):  # noqa: F811
    path = f"/items/{item['id']}"
    await _ready(owner, media, path, jpeg())
    base = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
    now = {"t": base + timedelta(minutes=3)}
    monkeypatch.setattr(images, "signing_hour", lambda n=None: (n or now["t"]).replace(minute=0, second=0, microsecond=0))

    async def urls():
        d = await owner.get(path)
        return d["images"][0]["variants"]["large"]["url"], d["images"][0]["urls_expire_at"]

    first = await urls()
    now["t"] = base + timedelta(minutes=58)
    assert await urls() == first
    assert datetime.fromisoformat(first[1]) == base + timedelta(hours=2)
    now["t"] = base + timedelta(hours=1, minutes=1)
    assert (await urls())[0] != first[0]


async def test_packs_tambien(owner, item, media):  # noqa: F811
    pack = await owner.pack("Pack boda", [(item["id"], 2)])
    path = f"/packs/{pack['id']}"
    await _ready(owner, media, path, png_rgba(), "image/png", filename="pack.png")
    d = await owner.get(path)
    assert d["images"][0]["content_type"] == "image/png"
    assert (await owner.get("/packs"))["items"][0]["cover"]["image_id"] == d["images"][0]["id"]
    assert (await owner.get(f"/items/{item['id']}"))["images"] == []  # la del pack no es del item


async def test_heic(owner, item, media):  # noqa: F811
    await _ready(owner, media, f"/items/{item['id']}", heic(), "image/heic", filename="IMG_0001.HEIC")


# ---------------------------------------------------------------------- validaciones


@pytest.mark.parametrize(("body", "status", "code"), [
    ({"content_type": "image/gif", "size_bytes": 10}, 400, "catalog.image_type_not_allowed"),
    ({"content_type": "application/pdf", "size_bytes": 10}, 400, "catalog.image_type_not_allowed"),
    ({"content_type": "image/jpeg", "size_bytes": 15 * 1024 * 1024 + 1}, 413, "catalog.image_too_big"),
    ({"content_type": "image/jpeg", "size_bytes": 0}, 422, "common.invalid_request"),
    ({"content_type": "image/jpeg"}, 422, "common.invalid_request"),
])
async def test_validaciones_de_tipo_y_tamano(owner, item, media, body, status, code):  # noqa: F811
    await owner.error("POST", f"/items/{item['id']}/images", status, code, json=body)


async def test_tipos_aceptados(owner, item, media):  # noqa: F811
    for ct in ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif", "IMAGE/JPEG; q=1"):
        await owner.post(f"/items/{item['id']}/images", {"content_type": ct, "size_bytes": 15 * 1024 * 1024})
    assert {i["content_type"] for i in await owner.get(f"/items/{item['id']}/images")} == {
        "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif",
    }


async def test_tope_de_20(owner, item, media, world):  # noqa: F811
    path = f"/items/{item['id']}/images"
    for _ in range(20):
        await owner.post(path, {"content_type": "image/jpeg", "size_bytes": 10})
    err = await owner.error("POST", path, 409, "catalog.images_limit", json={"content_type": "image/jpeg", "size_bytes": 1})
    assert err["params"] == {"max": 20}
    # Las fallidas no cuentan.
    with admin(world.pg) as c:
        c.execute("UPDATE catalog.images SET status = 'failed', error_code = 'catalog.image_invalid'"
                  " WHERE id = (SELECT id FROM catalog.images LIMIT 1)")
    await owner.post(path, {"content_type": "image/jpeg", "size_bytes": 1})


async def test_tope_con_subidas_simultaneas(owner, item, media, monkeypatch):  # noqa: F811
    path = f"/items/{item['id']}/images"
    for _ in range(18):
        await owner.post(path, {"content_type": "image/jpeg", "size_bytes": 10})

    async def slow(rule):
        await asyncio.sleep(0.2)

    monkeypatch.setattr(images, "after_lock", slow)
    rs = await asyncio.gather(*[
        owner.req("POST", path, json={"content_type": "image/jpeg", "size_bytes": 10}) for _ in range(4)
    ])
    assert sorted(r.status_code for r in rs) == [201, 201, 409, 409]
    assert len(await owner.get(path)) == 20


async def test_sin_storage_configurado_503(owner, item):
    await owner.error("POST", f"/items/{item['id']}/images", 503, "catalog.images_unavailable",
                      json={"content_type": "image/jpeg", "size_bytes": 10})
    assert (await owner.get(f"/items/{item['id']}"))["images"] == []  # el resto anda igual


async def test_dueno_inexistente_o_de_otro_negocio(world, owner, media):  # noqa: F811
    zero = "00000000-0000-0000-0000-000000000000"
    body = {"content_type": "image/jpeg", "size_bytes": 10}
    await owner.error("POST", f"/items/{zero}/images", 404, "catalog.item_not_found", json=body)
    await owner.error("POST", f"/packs/{zero}/images", 404, "catalog.pack_not_found", json=body)
    other = await (await world.as_("owner-b@x.test", "tenant-b")).item("De B")
    await owner.error("POST", f"/items/{other['id']}/images", 404, "catalog.item_not_found", json=body)


# -------------------------------------------------------------------------- complete


async def test_complete_sin_objeto_o_distinto(owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}/images"
    up = await owner.post(path, {"content_type": "image/jpeg", "size_bytes": 1000})
    done = f"{path}/{up['image_id']}/complete"
    await owner.error("POST", done, 409, "catalog.image_upload_missing")

    key = media.put(up, b"x" * 999)  # otro tamaño
    await owner.error("POST", done, 409, "catalog.image_upload_mismatch")
    assert key not in media.storage.objects  # se borró

    media.put(up, b"x" * 1000, "image/png")  # otro tipo
    await owner.error("POST", done, 409, "catalog.image_upload_mismatch")
    assert key not in media.storage.objects

    (img,) = await owner.get(path)
    assert img["status"] == "pending"  # se puede volver a subir
    media.put(up, b"x" * 1000)
    assert (await owner.post(done, expect=200))["status"] == "processing"
    assert [iid for _, iid in media.processed] == [UUID(up["image_id"])]


async def test_complete_idempotente(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    img = await upload(owner, path, jpeg(), media=media)
    again = await owner.post(f"{path}/images/{img['id']}/complete", expect=200)
    assert again["status"] == "processing"
    assert len(media.processed) == 1  # no se encola dos veces
    await media.run()
    assert (await owner.post(f"{path}/images/{img['id']}/complete", expect=200))["status"] == "ready"
    assert actions(world.pg).count("catalog.image_added") == 1


async def test_complete_si_no_se_puede_encolar_queda_pending(owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}/images"
    up = await owner.post(path, {"content_type": "image/jpeg", "size_bytes": 3})
    media.put(up, b"abc")
    media.fail_enqueue = True
    await owner.error("POST", f"{path}/{up['image_id']}/complete", 503, "catalog.images_unavailable")
    assert (await owner.get(path))[0]["status"] == "pending"
    media.fail_enqueue = False
    assert (await owner.post(f"{path}/{up['image_id']}/complete", expect=200))["status"] == "processing"


async def test_imagen_invalida_queda_failed(owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    await upload(owner, path, b"no soy un jpeg" * 10, media=media)
    assert await media.run() == ["failed"]
    (img,) = await owner.get(f"{path}/images")
    assert (img["status"], img["error_code"], img["variants"]) == ("failed", "catalog.image_invalid", None)
    assert (await owner.get(path))["images"] == []


async def test_procesar_dos_veces_es_idempotente(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    img = await upload(owner, path, jpeg(), media=media)
    tid, iid = media.processed[0]
    assert await media.run() == ["ready"]
    before = dict(media.storage.objects)
    assert await image_jobs.process_image(tid, iid, media.storage) == "ready"
    assert media.storage.objects == before
    assert img["id"] == str(iid)


async def test_borrada_mientras_se_procesa_no_deja_objetos(owner, item, media, monkeypatch):  # noqa: F811
    path = f"/items/{item['id']}"
    img = await upload(owner, path, jpeg(), media=media)
    real = image_jobs.image_processing.process

    def process_and_delete(*a, **kw):
        out = real(*a, **kw)
        asyncio.run_coroutine_threadsafe(owner.delete(f"{path}/images/{img['id']}"), loop).result()
        return out

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(image_jobs.image_processing, "process", process_and_delete)
    assert await media.run() == ["missing"]
    assert not [k for k in media.storage.objects if img["id"] in k]


# --------------------------------------------------------------- orden, portada, texto


async def test_orden_y_portada(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    a = await _ready(owner, media, path, jpeg(color=(255, 0, 0)), filename="a.jpg")
    b = await _ready(owner, media, path, jpeg(color=(0, 255, 0)), filename="b.jpg")
    c = await upload(owner, path, jpeg(color=(0, 0, 255)), media=media, filename="c.jpg")  # processing

    def order(lst):
        return [i["original_filename"] for i in lst]

    assert order(await owner.get(f"{path}/images")) == ["a.jpg", "b.jpg", "c.jpg"]
    assert (await owner.get(path))["cover"]["image_id"] == a["id"]

    # c (todavía processing) al principio: la portada sigue siendo la primera `ready`.
    out = await owner.put(f"{path}/images/order", {"image_ids": [c["id"], b["id"], a["id"]]})
    assert order(out) == ["c.jpg", "b.jpg", "a.jpg"]
    assert [i["position"] for i in out] == [0, 1, 2]
    assert [i["is_cover"] for i in out] == [False, True, False]
    d = await owner.get(path)
    assert d["cover"]["image_id"] == b["id"]
    assert [i["id"] for i in d["images"]] == [b["id"], a["id"]]
    await media.run()
    assert (await owner.get(path))["cover"]["image_id"] == c["id"]

    # Falta una, sobra una o se repite: 409.
    for ids in ([a["id"], b["id"]], [a["id"], b["id"], c["id"], item["id"]], [a["id"], a["id"], b["id"]]):
        await owner.error("PUT", f"{path}/images/order", 409, "catalog.images_order_mismatch", json={"image_ids": ids})

    # PATCH position: mover a la primera y a "más allá del final" (= última).
    assert (await owner.patch(f"{path}/images/{a['id']}", {"position": 0}))["position"] == 0
    assert order(await owner.get(f"{path}/images")) == ["a.jpg", "c.jpg", "b.jpg"]
    assert (await owner.patch(f"{path}/images/{a['id']}", {"position": 99}))["position"] == 2
    assert order(await owner.get(f"{path}/images")) == ["c.jpg", "b.jpg", "a.jpg"]
    await owner.error("PATCH", f"{path}/images/{a['id']}", 422, "common.invalid_request", json={"position": None})

    out = await owner.patch(f"{path}/images/{b['id']}", {"alt_text": "  Esfera verde  "})
    assert out["alt_text"] == "Esfera verde"
    assert (await owner.patch(f"{path}/images/{b['id']}", {"alt_text": ""}))["alt_text"] is None
    acts = actions(world.pg)
    assert acts.count("catalog.images_reordered") == 3 and acts.count("catalog.image_updated") == 2


async def test_borrado(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    a = await _ready(owner, media, path, jpeg(), filename="a.jpg")
    b = await _ready(owner, media, path, jpeg(), filename="b.jpg")
    prefix_a = f"t/{world.ids['a']}/items/{item['id']}/{a['id']}/"
    assert len([k for k in media.storage.objects if k.startswith(prefix_a)]) == 4  # original + 3 variantes

    await owner.delete(f"{path}/images/{a['id']}")
    assert media.deletes == [(world.ids["a"], prefix_a)]
    await media.run()
    assert not [k for k in media.storage.objects if k.startswith(prefix_a)]
    (left,) = await owner.get(f"{path}/images")
    assert (left["id"], left["position"], left["is_cover"]) == (b["id"], 0, True)
    await owner.error("DELETE", f"{path}/images/{a['id']}", 404, "catalog.image_not_found")
    # Por otro dueño: 404 aunque el id exista.
    other = await owner.item("Otro")
    await owner.error("DELETE", f"/items/{other['id']}/images/{b['id']}", 404, "catalog.image_not_found")
    assert "catalog.image_deleted" in actions(world.pg)


async def test_borrado_si_no_se_puede_encolar_igual_borra(owner, item, media, monkeypatch):  # noqa: F811
    async def broken(*a):
        raise RuntimeError("hatchet caído")

    monkeypatch.setattr(images, "enqueue_delete", broken)
    img = await _ready(owner, media, f"/items/{item['id']}", jpeg())
    await owner.delete(f"/items/{item['id']}/images/{img['id']}")
    assert await owner.get(f"/items/{item['id']}/images") == []


# ------------------------------------------------------------------------- permisos


@pytest.mark.parametrize("role", ["seller", "logistics"])
async def test_seller_y_logistics_leen_pero_no_suben(world, owner, item, media, role):  # noqa: F811
    img = await _ready(owner, media, f"/items/{item['id']}", jpeg())
    cat = await world.as_(f"{role}@x.test")
    path = f"/items/{item['id']}/images"
    assert (await cat.get(f"/items/{item['id']}"))["images"][0]["id"] == img["id"]
    assert len(await cat.get(path)) == 1
    for method, p, body in [
        ("POST", path, {"content_type": "image/jpeg", "size_bytes": 1}),
        ("POST", f"{path}/{img['id']}/complete", None),
        ("PATCH", f"{path}/{img['id']}", {"alt_text": "x"}),
        ("PUT", f"{path}/order", {"image_ids": [img["id"]]}),
        ("DELETE", f"{path}/{img['id']}", None),
    ]:
        await cat.error(method, p, 403, "auth.forbidden", json=body)


@pytest.mark.parametrize("email", ["manager@x.test", "admin@x.test"])
async def test_manager_y_plataforma_suben(world, item, media, email):  # noqa: F811
    cat = await world.as_(email)
    await _ready(cat, media, f"/items/{item['id']}", jpeg())


# ------------------------------------------------------------------- RLS y FKs


async def test_rls_y_fks_compuestas(world, owner, item, media):  # noqa: F811
    await _ready(owner, media, f"/items/{item['id']}", jpeg())
    owner_b = await world.as_("owner-b@x.test", "tenant-b")
    item_b = await owner_b.item("De B")
    await _ready(owner_b, media, f"/items/{item_b['id']}", jpeg())
    a, b = world.ids["a"], world.ids["b"]
    with app_rw(world.pg) as c:
        set_ctx(c, tenant_id=b)
        assert c.execute("SELECT count(*) FROM catalog.images WHERE tenant_id = %s", (a,)).fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM catalog.images").fetchone()[0] == 1
        assert c.execute("DELETE FROM catalog.images WHERE tenant_id = %s", (a,)).rowcount == 0
        set_ctx(c)
        assert c.execute("SELECT count(*) FROM catalog.images").fetchone()[0] == 0
        set_ctx(c, tenant_id=a)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(
                "INSERT INTO catalog.images (tenant_id, item_id, storage_key, content_type, size_bytes)"
                " VALUES (%s, %s, 'x', 'image/jpeg', 1)", (b, item_b["id"]),
            )

    def insert(c, tenant, item_id=None, pack_id=None, key=None, **extra):
        cols = {"tenant_id": tenant, "item_id": item_id, "pack_id": pack_id, "content_type": "image/jpeg",
                "size_bytes": 1, **extra}
        image_id = "11111111-1111-1111-1111-111111111111"
        owner_part = f"items/{item_id}" if item_id else f"packs/{pack_id}"
        cols["id"] = image_id
        cols["storage_key"] = key or f"t/{tenant}/{owner_part}/{image_id}/"
        c.execute(
            f"INSERT INTO catalog.images ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
            list(cols.values()),
        )

    # FK compuesta: aun como superusuario, una foto de A no puede apuntar a un item de B.
    with admin(world.pg) as c, pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert(c, a, item_id=item_b["id"])
    pack = await owner.pack("P", [(item["id"], 1)])
    for bad, exc in [
        ({"item_id": item["id"], "pack_id": pack["id"]}, psycopg.errors.CheckViolation),  # dos dueños
        ({}, psycopg.errors.CheckViolation),  # ninguno
        ({"item_id": item["id"], "key": f"t/{b}/items/{item['id']}/x/"}, psycopg.errors.CheckViolation),
        ({"item_id": item["id"], "status": "ready"}, psycopg.errors.CheckViolation),  # sin dimensiones
        ({"item_id": item["id"], "status": "failed"}, psycopg.errors.CheckViolation),  # sin error_code
        ({"item_id": item["id"], "content_type": "image/gif"}, psycopg.errors.CheckViolation),
    ]:
        with admin(world.pg) as c, pytest.raises(exc):
            insert(c, a, **bad)
    with admin(world.pg) as c:
        insert(c, a, pack_id=pack["id"])
        # ON DELETE CASCADE con el dueño.
        c.execute("DELETE FROM catalog.packs WHERE id = %s", (pack["id"],))
        assert c.execute("SELECT count(*) FROM catalog.images WHERE pack_id = %s", (pack["id"],)).fetchone()[0] == 0


# --------------------------------------------------------------------------- cleanup


async def test_cleanup(world, owner, item, media):  # noqa: F811
    path = f"/items/{item['id']}"
    a = world.ids["a"]
    ready = await _ready(owner, media, path, jpeg())
    old_pending = await owner.post(f"{path}/images", {"content_type": "image/jpeg", "size_bytes": 5})
    media.put(old_pending, b"12345")
    new_pending = await owner.post(f"{path}/images", {"content_type": "image/jpeg", "size_bytes": 5})
    media.put(new_pending, b"12345")
    stuck = await upload(owner, path, jpeg(), media=media)  # processing, sin worker
    fresh = await upload(owner, path, jpeg(), media=media)
    media.processed.clear()
    with admin(world.pg) as c:
        c.execute("ALTER TABLE catalog.images DISABLE TRIGGER set_updated_at")
        try:
            c.execute("UPDATE catalog.images SET created_at = now() - interval '25 hours' WHERE id = %s",
                      (old_pending["image_id"],))
            c.execute("UPDATE catalog.images SET updated_at = now() - interval '2 hours' WHERE id = %s", (stuck["id"],))
        finally:
            c.execute("ALTER TABLE catalog.images ENABLE TRIGGER set_updated_at")

    old = timedelta(hours=25)
    orphan_old = f"t/{a}/items/{item['id']}/{UUID(int=1)}/original"
    orphan_new = f"t/{a}/items/{item['id']}/{UUID(int=2)}/original"
    gone_tenant = f"t/{UUID(int=3)}/packs/{UUID(int=4)}/{UUID(int=5)}/thumb.webp"
    media.storage.upload(orphan_old, b"x", "image/jpeg", age=old)
    media.storage.upload(orphan_new, b"x", "image/jpeg")
    media.storage.upload(gone_tenant, b"x", "image/webp", age=old)
    media.storage.upload("otra-cosa/backup.txt", b"x", "text/plain", age=old)  # fuera de t/: no se toca
    for k, o in media.storage.objects.items():  # lo de filas existentes, viejo: no se toca
        if ready["id"] in k:
            o.last_modified -= old

    r = await image_jobs.cleanup(media.storage)
    assert (r.pending_deleted, r.stuck_failed, r.orphan_objects_deleted, r.errors) == (1, 1, 2, [])
    left = {i["id"]: i for i in await owner.get(f"{path}/images")}
    assert set(left) == {ready["id"], new_pending["image_id"], stuck["id"], fresh["id"]}
    assert (left[stuck["id"]]["status"], left[stuck["id"]]["error_code"]) == (
        "failed", "catalog.image_processing_failed",
    )
    assert left[fresh["id"]]["status"] == "processing"
    keys = set(media.storage.objects)
    assert not [k for k in keys if old_pending["image_id"] in k]
    assert orphan_old not in keys and gone_tenant not in keys
    assert {orphan_new, "otra-cosa/backup.txt"} <= keys
    assert [k for k in keys if new_pending["image_id"] in k] and len([k for k in keys if ready["id"] in k]) == 4

    # Segunda corrida: nada.
    r = await image_jobs.cleanup(media.storage)
    assert (r.pending_deleted, r.stuck_failed, r.orphan_objects_deleted) == (0, 0, 0)


async def test_delete_objects_solo_del_negocio(world, media):  # noqa: F811
    a, b = world.ids["a"], world.ids["b"]
    media.storage.upload(f"t/{b}/items/x/y/original", b"x", "image/jpeg")
    for bad in (f"t/{b}/items/x/y/", f"t/{a}/../{b}/", f"t/{a}", "t/"):
        with pytest.raises(ValueError):
            await image_jobs.delete_objects(a, bad, media.storage)
    assert len(media.storage.objects) == 1
