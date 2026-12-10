"""Etiquetas: normalización, autocompletado por uso, renombrar, unir y borrar."""

import pytest
from app.modules.catalog.tags import normalize
from catalog_helpers import actions, world  # noqa: F401


@pytest.mark.parametrize("raw", ["Rosa", "rosa", "rósa", " rosa ", "ROSA", "Rósa"])
def test_normalizacion(raw):
    assert normalize(raw) == "rosa"


def test_normalizacion_espacios_y_acentos():
    assert normalize("  Azul   Rey ") == "azul rey"
    assert normalize("Temática  Íntima") == "tematica intima"


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


async def test_misma_etiqueta_con_variantes(owner):
    a = await owner.item("A", tags={"colors": ["Rosa", "rósa"], "styles": ["Glam"]})
    b = await owner.item("B", tags={"colors": [" rosa "]})
    assert a["tags"]["colors"] == b["tags"]["colors"]
    assert [t["name"] for t in a["tags"]["colors"]] == ["Rosa"]  # el nombre de la primera vez
    assert a["tags"]["styles"][0]["name"] == "Glam"
    # Mismo nombre, otro tipo: otra etiqueta
    c = await owner.item("C", tags={"themes": ["Rosa"]})
    assert c["tags"]["themes"][0]["id"] != a["tags"]["colors"][0]["id"]
    tags = await owner.get("/tags", params={"kind": "color"})
    assert [(t["name"], t["usage_count"]) for t in tags] == [("Rosa", 2)]


async def test_autocompletado_ordenado_por_uso(owner):
    await owner.item("A", tags={"colors": ["Rojo", "Rosa", "Rosado"]})
    await owner.item("B", tags={"colors": ["Rosado", "Rosa"]})
    await owner.item("C", tags={"colors": ["Rosado"]})
    i = await owner.item("D", tags={"colors": ["Rosa viejo"]})
    await owner.pack("P", [(i["id"], 1)], tags={"colors": ["Rosa viejo"]})
    tags = await owner.get("/tags", params={"kind": "color", "q": "ROS"})
    assert [(t["name"], t["usage_count"]) for t in tags] == [("Rosado", 3), ("Rosa", 2), ("Rosa viejo", 2)]
    assert tags[2]["item_count"] == tags[2]["pack_count"] == 1
    # Sin acentos ni mayúsculas en la búsqueda
    assert [t["name"] for t in await owner.get("/tags", params={"q": "rósa v"})] == ["Rosa viejo"]
    assert len(await owner.get("/tags", params={"kind": "color", "limit": 1})) == 1
    assert await owner.get("/tags", params={"kind": "style"}) == []
    await owner.error("GET", "/tags", 422, "common.invalid_request", params={"kind": "material"})


async def test_nombres_invalidos(owner):
    await owner.error("POST", "/items", 400, "catalog.tag_name_invalid",
                      json={"name": "X", "rental_price": "1.00", "tags": {"colors": ["   "]}})
    await owner.error("POST", "/items", 400, "catalog.tag_name_invalid",
                      json={"name": "X", "rental_price": "1.00", "tags": {"colors": ["x" * 61]}})


async def test_renombrar(owner, world):  # noqa: F811
    i = await owner.item("A", tags={"colors": ["Rosa", "Azul"]})
    rosa, azul = (t["id"] for t in sorted(i["tags"]["colors"], key=lambda t: t["name"], reverse=True))
    r = await owner.patch(f"/tags/{rosa}", {"name": "Rosa  pastel"})
    assert (r["name"], r["usage_count"]) == ("Rosa pastel", 1)
    # Cambiar solo mayúsculas o acentos de la misma etiqueta: vale
    assert (await owner.patch(f"/tags/{rosa}", {"name": "rosa pástel"}))["name"] == "rosa pástel"
    # Choca con otra del mismo tipo (normalizada) → 409
    err = await owner.error("PATCH", f"/tags/{rosa}", 409, "catalog.tag_name_taken", json={"name": "AZUL"})
    assert err["params"] == {"name": "AZUL"}
    # Con una de otro tipo no choca
    await owner.item("B", tags={"themes": ["Boda"]})
    await owner.patch(f"/tags/{azul}", {"name": "Boda"})
    assert "catalog.tag_renamed" in actions(world.pg)


async def test_unir_sin_duplicar(owner, world):  # noqa: F811
    a = await owner.item("A", tags={"colors": ["Rosa", "Fucsia"]})
    b = await owner.item("B", tags={"colors": ["Fucsia"]})
    c = await owner.item("C", tags={"colors": ["Rosa"]})
    await owner.pack("P", [(a["id"], 1)], tags={"colors": ["Fucsia"]})
    ids = {t["name"]: t["id"] for t in a["tags"]["colors"]}
    merged = await owner.post(f"/tags/{ids['Fucsia']}/merge", {"into_tag_id": ids["Rosa"]}, expect=200)
    assert (merged["id"], merged["item_count"], merged["pack_count"]) == (ids["Rosa"], 3, 1)
    for it in (a, b, c):
        detail = await owner.get(f"/items/{it['id']}")
        assert [t["name"] for t in detail["tags"]["colors"]] == ["Rosa"]
    assert [t["name"] for t in await owner.get("/tags", params={"kind": "color"})] == ["Rosa"]
    await owner.error("PATCH", f"/tags/{ids['Fucsia']}", 404, "catalog.tag_not_found", json={"name": "x"})
    assert "catalog.tag_merged" in actions(world.pg)


async def test_unir_reglas(owner):
    i = await owner.item("A", tags={"colors": ["Rosa"], "themes": ["Boda"]})
    rosa, boda = i["tags"]["colors"][0]["id"], i["tags"]["themes"][0]["id"]
    await owner.error("POST", f"/tags/{rosa}/merge", 400, "catalog.tag_merge_kind_mismatch", json={"into_tag_id": boda})
    await owner.error("POST", f"/tags/{rosa}/merge", 400, "catalog.tag_merge_self", json={"into_tag_id": rosa})


async def test_borrar_en_uso_sin_y_con_force(owner, world):  # noqa: F811
    a = await owner.item("A", tags={"colors": ["Rosa"]})
    await owner.pack("P", [(a["id"], 1)], tags={"colors": ["Rosa"]})
    rosa = a["tags"]["colors"][0]["id"]
    err = await owner.error("DELETE", f"/tags/{rosa}", 409, "catalog.tag_in_use")
    assert err["params"] == {"count": 2}
    await owner.delete(f"/tags/{rosa}", params={"force": "true"})
    assert (await owner.get(f"/items/{a['id']}"))["tags"]["colors"] == []
    assert await owner.get("/tags") == []
    # Sin uso se borra sin force
    b = await owner.item("B", tags={"styles": ["Boho"]})
    await owner.patch(f"/items/{b['id']}", {"tags": {"styles": []}})
    await owner.delete(f"/tags/{b['tags']['styles'][0]['id']}")
    assert actions(world.pg).count("catalog.tag_deleted") == 2


async def test_etiquetas_de_otro_negocio_no_se_ven(owner, world):  # noqa: F811
    i = await owner.item("A", tags={"colors": ["Rosa"]})
    other = await world.as_("owner-b@x.test", "tenant-b")
    assert await other.get("/tags") == []
    await other.error("PATCH", f"/tags/{i['tags']['colors'][0]['id']}", 404, "catalog.tag_not_found", json={"name": "x"})
    b = await other.item("B", tags={"colors": ["Rosa"]})
    assert b["tags"]["colors"][0]["id"] != i["tags"]["colors"][0]["id"]
