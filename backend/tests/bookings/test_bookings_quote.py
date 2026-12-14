"""Cotización enviable (R3b): link público, página y PDF, aceptación, versión, renovación, "registrar
seña y confirmar", condiciones por negocio, permisos, aislamiento y rate limit."""

import io
import json
import uuid
from datetime import datetime, timedelta

import pytest
from app.core.errors import DomainError
from app.modules.bookings import quote
from bookings_helpers import SV, Api, admin, at, custom, item, shop, world  # noqa: F401
from pypdf import PdfReader

FORM = "application/x-www-form-urlencoded"


@pytest.fixture(autouse=True)
def events(monkeypatch):
    """El evento de Hatchet: se registra en una lista (sin Hatchet)."""
    sent: list[tuple] = []

    async def fake(tenant_id, booking_id, acceptance_id):
        sent.append((tenant_id, booking_id, acceptance_id))

    monkeypatch.setattr(quote, "notify_accepted", fake)
    quote.accept_limiter.reset()
    yield sent
    quote.accept_limiter.reset()


async def _quoted(shop, lines=None, **kw) -> dict:  # noqa: F811
    o = shop.owner
    b = await o.booking(lines or [item(shop.arco["id"]), custom("Flete", "10.00")], notes="Nota interna secreta", **kw)
    return await o.to(b["id"], "quoted")


async def _link(o: Api, booking_id: str) -> str:
    out = await o.post(f"/bookings/{booking_id}/quote-link", expect=200)
    return out["url"].rsplit("/", 1)[1]


async def _accept(pub, token: str, version: int, name: str = "Valeria López", agree: str | None = "1", **headers):
    data = {"name": name, "quote_version": str(version), **({"agree": agree} if agree else {})}
    return await pub.post(f"/q/{token}/accept", data=data, headers=headers)


def _pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def _sql(w, sql: str, *params):
    with admin(w.pg) as c:
        return c.execute(sql, params).fetchall()


# ------------------------------------------------------------------------ token


async def test_token_resuelve_solo_su_reserva(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    draft = await o.booking([custom("Flete", "5.00")])
    await o.error("POST", f"/bookings/{draft['id']}/quote-link", 409, "bookings.quote_link_not_quoted")
    assert await o.get(f"/bookings/{draft['id']}/quote-link") == {"active": False, "url": None, "created_at": None}

    b = await _quoted(shop)
    assert b["quote_link_active"] is False
    t1 = await _link(o, b["id"])
    assert len(t1) >= 43
    got = await o.get(f"/bookings/{b['id']}/quote-link")
    assert got["active"] and got["url"] == f"https://deco.example.test/q/{t1}"
    assert (await o.get(f"/bookings/{b['id']}"))["quote_link_active"] is True
    # En la base no hay un link sin hash, y el hash es el sha256 del token
    [(stored_hash,)] = _sql(w, "SELECT token_hash FROM bookings.booking_quote_links WHERE token = %s", t1)
    from app.core.security import token_hash
    assert bytes(stored_hash) == token_hash(t1)

    pub = await w.make_client()
    r = await pub.get(f"/q/{t1}")
    assert r.status_code == 200 and b["code"] in r.text and "Alfa" in r.text

    # Regenerar invalida el anterior
    t2 = await _link(o, b["id"])
    assert t2 != t1
    assert (await pub.get(f"/q/{t1}")).status_code == 404
    assert (await pub.get(f"/q/{t2}")).status_code == 200
    # Revocar
    await o.req("DELETE", f"/bookings/{b['id']}/quote-link", 204)
    r = await pub.get(f"/q/{t2}")
    assert r.status_code == 404 and "Este link ya no está disponible" in r.text and b["code"] not in r.text
    assert (await o.get(f"/bookings/{b['id']}/quote-link"))["active"] is False
    for bad in ("x" * 43, "a" * 300, "%2e%2e"):
        assert (await pub.get(f"/q/{bad}")).status_code == 404
        assert (await pub.get(f"/q/{bad}/pdf")).status_code == 404

    # Otro negocio: su token muestra solo lo suyo; desde A no se llega a sus reservas
    cb = await w.as_("owner-b@x.test", "tenant-b")
    ob = Api(cb.client, "tenant-b")
    bb = await ob.booking([custom("Algo de Beta", "50.00")], title="Fiesta Beta")
    await ob.to(bb["id"], "quoted")
    tb = await _link(ob, bb["id"])
    r = await pub.get(f"/q/{tb}")
    assert r.status_code == 200 and "Fiesta Beta" in r.text and "Beta" in r.text
    assert "Alfa" not in r.text and "Cumple" not in r.text and "Cliente de prueba" in r.text
    await o.error("GET", f"/bookings/{bb['id']}/quote-link", 404, "bookings.booking_not_found")
    await o.error("POST", f"/bookings/{bb['id']}/quote-link", 404, "bookings.booking_not_found")
    await o.error("GET", f"/bookings/{bb['id']}/pdf", 404, "bookings.booking_not_found")

    # Negocio suspendido: la página no está disponible
    _sql(w, "UPDATE platform.tenants SET status = 'suspended' WHERE slug = 'tenant-b' RETURNING id")
    assert (await pub.get(f"/q/{tb}")).status_code == 404


# ------------------------------------------------------------------- página


async def test_pagina_por_estado_y_sin_datos_internos(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    other = await o.booking([custom("Otra cosa", "1.00")], customer_id=(await o.customer("Persona Ajena"))["id"],
                            title="Ajena")
    b = await _quoted(shop, venue_address="Calle La Mascota 123")
    await shop.cat.patch(f"/items/{shop.arco['id']}", {"rental_price": "99.00"})  # el catálogo cambia después
    token = await _link(o, b["id"])
    pub = await w.make_client()

    r = await pub.get(f"/q/{token}")
    html = r.text
    assert r.status_code == 200
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert '<meta name="robots" content="noindex, nofollow">' in html
    assert f'action="/q/{token}/accept"' in html and "Leí y acepto las condiciones" in html
    for visible in (b["code"], "Cumple", "Cliente de prueba", "Arco dorado", "$35.00", "Flete", "$45.00", "$22.50",
                    "Calle La Mascota 123", "Condiciones de la reserva", "Elementos y packs", "Otros"):
        assert visible in html, visible
    # Nada interno: ids, notas, precio de catálogo, ediciones, otros clientes, el slug
    for hidden in (b["id"], b["customer"]["id"], shop.arco["id"], "Nota interna secreta", "$99.00", "99.00",
                   "Persona Ajena", "Ajena", other["id"], "tenant-a", "edited", "editada"):
        assert hidden not in html, hidden

    # Vencida: aviso, WhatsApp para pedir una nueva y sin aceptar
    await o.patch("/bookings/settings", {"contact_phone": "7012-3456"})
    _sql(w, "UPDATE bookings.bookings SET quote_expires_at = now() - interval '1 day' WHERE id = %s RETURNING id",
         b["id"])
    html = (await pub.get(f"/q/{token}")).text
    assert 'data-state="expired"' in html and "Esta cotización venció el" in html
    assert "https://wa.me/50370123456?text=" in html and "accept" not in html.split("<footer")[0].split("<main")[1]

    # Confirmada: solo lectura, aviso y saldo
    _sql(w, "UPDATE bookings.bookings SET quote_expires_at = now() + interval '1 day' WHERE id = %s RETURNING id",
         b["id"])
    await o.post(f"/bookings/{b['id']}/payments", {"kind": "deposit", "amount": "20.00", "method": "cash"})
    await o.to(b["id"], "confirmed")
    html = (await pub.get(f"/q/{token}")).text
    assert 'data-state="confirmed"' in html and "Reserva confirmada" in html and "Saldo pendiente: $25.00." in html
    assert "<form" not in html

    # Cancelada: la página neutra
    await o.to(b["id"], "cancelled")
    r = await pub.get(f"/q/{token}")
    assert r.status_code == 404 and "Este link ya no está disponible" in r.text and b["code"] not in r.text


async def test_miniatura_embebida_sin_url_firmada(shop):  # noqa: F811
    from app.core import storage
    from PIL import Image

    mem = storage.MemoryMediaStorage()
    storage.set_media_storage(mem)
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (156, 74, 58)).save(buf, "WEBP")
    image_id = uuid.uuid4()
    prefix = f"t/{shop.w.ids['a']}/items/{shop.arco['id']}/{image_id}/"
    key = f"{prefix}thumb.webp"
    mem.upload(key, buf.getvalue(), "image/webp")
    variants = {"thumb": {"key": key, "width": 8, "height": 8, "bytes": len(buf.getvalue())}}
    _sql(shop.w, "INSERT INTO catalog.images (id, tenant_id, item_id, storage_key, status, content_type, size_bytes,"
                 " width, height, variants) VALUES (%s, %s, %s, %s, 'ready', 'image/jpeg', 1, 8, 8, %s) RETURNING id",
         image_id, shop.w.ids["a"], shop.arco["id"], prefix, json.dumps(variants))
    b = await _quoted(shop)
    token = await _link(shop.owner, b["id"])
    pub = await shop.w.make_client()
    html = (await pub.get(f"/q/{token}")).text
    assert 'src="data:image/webp;base64,' in html and "memory://" not in html
    r = await pub.get(f"/q/{token}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


# ---------------------------------------------------------------- aceptación


async def test_aceptar_version_idempotente_vieja_y_vencida(shop, events):  # noqa: F811
    o, w = shop.owner, shop.w
    b = await _quoted(shop)
    assert b["quote_version"] == 1 and b["accepted_at"] is None and b["last_acceptance"] is None
    token = await _link(o, b["id"])
    pub = await w.make_client()

    # Sin marcar "Leí y acepto" o sin nombre: no se acepta
    r = await _accept(pub, token, 1, agree=None)
    assert r.status_code == 422 and "Leí y acepto las condiciones" in r.text
    r = await _accept(pub, token, 1, name="   ")
    assert r.status_code == 422 and "Escriba su nombre para aceptar." in r.text

    r = await _accept(pub, token, 1, **{"user-agent": "Mozilla/5.0 (iPhone)"})
    assert r.status_code == 303 and r.headers["location"] == f"/q/{token}?accepted=1"
    html = (await pub.get(r.headers["location"])).text
    assert "¡Gracias! Recibimos su aceptación." in html and "Aceptada por Valeria López el" in html
    assert "<form" not in html
    d = await o.get(f"/bookings/{b['id']}")
    assert d["accepted_at"] is not None
    assert d["last_acceptance"]["customer_name"] == "Valeria López" and d["last_acceptance"]["quote_version"] == 1
    assert len(events) == 1 and str(events[0][1]) == b["id"]
    [(ip, ua)] = _sql(w, "SELECT host(ip), user_agent FROM bookings.booking_acceptances WHERE booking_id = %s",
                      b["id"])
    assert (ip, ua) == ("203.0.113.7", "Mozilla/5.0 (iPhone)")

    # Idempotente: la misma versión otra vez no crea otra fila ni otro evento
    r = await _accept(pub, token, 1, name="Otra persona")
    assert r.status_code == 303
    assert _sql(w, "SELECT count(*) FROM bookings.booking_acceptances WHERE booking_id = %s", b["id"]) == [(1,)]
    assert len(events) == 1

    # Versión vieja: 409 y la página pide ver la nueva
    upd = await o.patch(f"/bookings/{b['id']}", {"title": "Cumple de Sofía"})
    assert upd["quote_version"] == 2 and upd["accepted_at"] is None
    assert upd["last_acceptance"]["quote_version"] == 1
    assert [x["code"] for x in upd["warnings"]] == ["bookings.warning.acceptance_invalidated"]
    r = await _accept(pub, token, 1)
    assert r.status_code == 409 and "La cotización cambió mientras la leía" in r.text and "Ver la versión nueva" in r.text

    # Vencida: 409
    _sql(w, "UPDATE bookings.bookings SET quote_expires_at = now() - interval '1 minute' WHERE id = %s RETURNING id",
         b["id"])
    r = await _accept(pub, token, 2)
    assert r.status_code == 409 and "venció" in r.text
    assert _sql(w, "SELECT count(*) FROM bookings.booking_acceptances WHERE booking_id = %s", b["id"]) == [(1,)]

    # Confirmada: ya no se acepta
    _sql(w, "UPDATE bookings.bookings SET quote_expires_at = now() + interval '1 day' WHERE id = %s RETURNING id",
         b["id"])
    await o.to(b["id"], "confirmed")
    assert (await _accept(pub, token, 2)).status_code == 409


async def test_snapshot_de_condiciones_con_zona_horaria_y_redondeo(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    await o.patch("/bookings/settings", {
        "quote_terms": "## Lo nuestro\n\n- Hasta el {expires_on}: seña {deposit_amount} ({deposit_percent}) de {total}.\n"
                       "- {business_name} confirma con la seña.",
    })
    b = await _quoted(shop, [custom("Flete", "10.25")])
    assert (b["total"], b["deposit_amount"]) == ("10.25", "5.13")  # 5.125 → 5.13 (mitad hacia arriba)
    token = await _link(o, b["id"])
    pub = await w.make_client()
    assert (await _accept(pub, token, b["quote_version"])).status_code == 303
    expires = (datetime.now(SV).date() + timedelta(days=3)).strftime("%d/%m/%Y")
    [(text, total, deposit)] = _sql(
        w, "SELECT terms_text, total::text, deposit_amount::text FROM bookings.booking_acceptances"
           " WHERE booking_id = %s", b["id"],
    )
    assert text == (f"## Lo nuestro\n\n- Hasta el {expires}: seña $5.13 (50 %) de $10.25.\n"
                    "- Alfa confirma con la seña.")
    assert (total, deposit) == ("10.25", "5.13")


async def test_handler_del_evento_registra_la_actividad_una_vez(shop, events):  # noqa: F811
    b = await _quoted(shop)
    token = await _link(shop.owner, b["id"])
    pub = await shop.w.make_client()
    await _accept(pub, token, 1)
    [(tenant_id, _, acceptance_id)] = events
    assert await quote.record_accepted(tenant_id, acceptance_id) is True
    assert await quote.record_accepted(tenant_id, acceptance_id) is False  # idempotente
    assert await quote.record_accepted(tenant_id, uuid.uuid4()) is False
    rows = _sql(shop.w, "SELECT actor_user_id, data FROM platform.audit_log WHERE action = 'bookings.quote_accepted'")
    assert len(rows) == 1 and rows[0][0] is None
    assert rows[0][1]["customer_name"] == "Valeria López" and rows[0][1]["number"] == b["number"]


# ---------------------------------------------------------------- versión


async def test_cambios_que_ve_el_cliente_suben_la_version_y_anulan_la_aceptacion(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    zone = await o.post("/booking-zones", {"name": "Santa Tecla", "transport_out_price": "35"})
    b = await _quoted(shop)
    token = await _link(o, b["id"])
    pub = await w.make_client()
    lines = [{"id": x["id"], "quantity": x["quantity"]} for x in b["lines"]]

    async def accepted() -> int:
        d = await o.get(f"/bookings/{b['id']}")
        assert (await _accept(pub, token, d["quote_version"])).status_code == 303
        assert (await o.get(f"/bookings/{b['id']}"))["accepted_at"] is not None
        return d["quote_version"]

    changes = [
        ("líneas", "PUT", f"/bookings/{b['id']}/lines", {"lines": [*lines, custom("Armado", "15.00")]}),
        ("fechas", "PATCH", f"/bookings/{b['id']}", {"event_start": at(0, 17)}),
        ("zona", "PATCH", f"/bookings/{b['id']}", {"zone_id": zone["id"]}),
        ("seña", "PATCH", f"/bookings/{b['id']}", {"deposit_amount": "10.00"}),
        ("renovar", "POST", f"/bookings/{b['id']}/renew", None),
    ]
    for what, method, path, body in changes:
        version = await accepted()
        r = await o.req(method, path, 200, json=body)
        out = r.json()
        assert out["quote_version"] == version + 1, what
        assert out["accepted_at"] is None, what
        assert "bookings.warning.acceptance_invalidated" in [x["code"] for x in out["warnings"]], what

    # Condiciones (del negocio): todas las cotizadas pasan a otra versión
    version = await accepted()
    await o.patch("/bookings/settings", {"quote_terms": "Condiciones nuevas para {business_name}."})
    d = await o.get(f"/bookings/{b['id']}")
    assert (d["quote_version"], d["accepted_at"]) == (version + 1, None)
    assert d["last_acceptance"]["quote_version"] == version
    assert "Condiciones nuevas para Alfa." in (await pub.get(f"/q/{token}")).text

    # Lo interno no: notas
    version = await accepted()
    out = await o.patch(f"/bookings/{b['id']}", {"notes": "Otra nota", "venue_notes": "Portón negro"})
    assert (out["quote_version"], out["warnings"]) == (version, [])
    assert out["accepted_at"] is not None
    # Las aceptaciones quedan como historia
    assert _sql(w, "SELECT count(*) FROM bookings.booking_acceptances WHERE booking_id = %s", b["id"]) == [(7,)]


async def test_renovar(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    b = await _quoted(shop)
    _sql(w, "UPDATE bookings.bookings SET quote_expires_at = now() - interval '2 days' WHERE id = %s RETURNING id",
         b["id"])
    await o.patch("/bookings/settings", {"quote_validity_days": 5})
    out = await o.post(f"/bookings/{b['id']}/renew", expect=200)
    expected = (datetime.now(SV).date() + timedelta(days=5)).isoformat()
    assert out["quote_expires_at"].startswith(f"{expected}T23:59:59")
    assert out["quote_version"] == b["quote_version"] + 1 and out["quote_issued_at"] is not None
    draft = await o.booking([custom("Flete", "5.00")])
    await o.error("POST", f"/bookings/{draft['id']}/renew", 409, "bookings.renew_not_quoted")
    assert any(a == "bookings.quote_renewed" for (a,) in _sql(w, "SELECT action FROM platform.audit_log"))


# ---------------------------------------------------- seña y confirmación


async def test_confirmar_con_sena(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    b = await _quoted(shop, [item(shop.mesa["id"]), custom("Flete", "5.00")])
    token = await _link(o, b["id"])
    pub = await w.make_client()
    await _accept(pub, token, 1)
    assert [x["id"] for x in (await o.get("/bookings", params={"awaiting_deposit": "true"}))["items"]] == [b["id"]]

    seller = await shop.as_("seller@x.test")
    await seller.error("POST", f"/bookings/{b['id']}/confirm-with-deposit", 403, "auth.forbidden",
                       json={"amount": "25.00", "method": "transfer", "force": True})
    out = await seller.post(f"/bookings/{b['id']}/confirm-with-deposit",
                            {"amount": "25.00", "method": "transfer", "note": "Transferencia BAC"}, expect=200)
    assert out["status"] == "confirmed" and out["confirmed_at"] is not None
    assert [(p["kind"], p["amount"], p["method"]) for p in out["payments"]] == [("deposit", "25.00", "transfer")]
    assert (out["deposit_paid"], out["balance"]) == ("25.00", "25.00")
    assert out["accepted_at"] is not None  # la aceptación sigue vigente
    assert (await o.get("/bookings", params={"awaiting_deposit": "true"}))["items"] == []
    html = (await pub.get(f"/q/{token}")).text
    assert "Reserva confirmada" in html and "Saldo pendiente: $25.00." in html

    # Sin stock: 409 y no queda nada (ni el pago)
    other = await _quoted(shop, [item(shop.mesa["id"])])
    err = await o.error("POST", f"/bookings/{other['id']}/confirm-with-deposit", 409, "bookings.insufficient_stock",
                        json={"amount": "20.00", "method": "cash"})
    assert err["params"]["items"][0]["needed"] == 1
    after = await o.get(f"/bookings/{other['id']}")
    assert (after["status"], after["payments"]) == ("quoted", [])
    assert _sql(w, "SELECT count(*) FROM bookings.payments WHERE booking_id = %s", other["id"]) == [(0,)]
    # MANAGE puede forzar
    forced = await o.post(f"/bookings/{other['id']}/confirm-with-deposit",
                          {"amount": "20.00", "method": "cash", "force": True}, expect=200)
    assert forced["status"] == "confirmed" and forced["overbooking_forced"] is True

    # Solo desde cotizada; monto > 0
    draft = await o.booking([custom("Flete", "5.00")])
    await o.error("POST", f"/bookings/{draft['id']}/confirm-with-deposit", 409, "bookings.invalid_transition",
                  json={"amount": "5.00", "method": "cash"})
    q = await _quoted(shop, [custom("Flete", "5.00")])
    await o.error("POST", f"/bookings/{q['id']}/confirm-with-deposit", 400, "bookings.payment_amount_invalid",
                  json={"amount": "0", "method": "cash"})
    assert (await o.get(f"/bookings/{q['id']}"))["status"] == "quoted"


async def test_zona_congelada_en_confirmadas(shop):  # noqa: F811
    o = shop.owner
    z1 = await o.post("/booking-zones", {"name": "Centro", "transport_out_price": "25"})
    z2 = await o.post("/booking-zones", {"name": "Lejos", "transport_out_price": "60"})
    b = await o.confirmed([custom("Flete", "5.00")], zone_id=z1["id"])
    await o.error("PATCH", f"/bookings/{b['id']}", 409, "bookings.zone_frozen", json={"zone_id": z2["id"]})
    await o.error("PATCH", f"/bookings/{b['id']}", 409, "bookings.zone_frozen", json={"zone_id": None})
    same = await o.patch(f"/bookings/{b['id']}", {"zone_id": z1["id"], "title": "Otro título"})  # sin cambio de zona
    assert same["zone"]["id"] == z1["id"]
    await o.to(b["id"], "quoted")
    back = await o.patch(f"/bookings/{b['id']}", {"zone_id": z2["id"]})
    assert back["zone"]["id"] == z2["id"]


# ------------------------------------------------------------ condiciones


async def test_condiciones_del_negocio(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    st = await o.get("/bookings/settings")
    assert (st["quote_terms"], st["contact_phone"]) == (None, None)
    err = await o.error("PATCH", "/bookings/settings", 422, "bookings.quote_terms_unknown_variable",
                        json={"quote_terms": "Hasta el {vence} con {total} y {}"})
    assert err["params"]["names"] == "{}, {vence}"
    await o.error("PATCH", "/bookings/settings", 422, "common.invalid_request", json={"quote_terms": "x" * 10_001})

    out = await o.patch("/bookings/settings", {"quote_terms": "  Pague {total}.  \n\n\n\nGracias.  ",
                                               "contact_phone": "7012 3456"})
    assert (out["quote_terms"], out["contact_phone"]) == ("Pague {total}.\n\nGracias.", "+50370123456")
    out = await o.patch("/bookings/settings", {"quote_terms": "   "})  # vacío = el texto por defecto
    assert out["quote_terms"] is None
    b = await _quoted(shop)
    token = await _link(o, b["id"])
    html = (await (await w.make_client()).get(f"/q/{token}")).text
    assert "Condiciones de la reserva" in html and "Cancelaciones y cambios" in html and "{" not in html.split(
        "</style>")[1]

    default = await o.get("/bookings/settings/quote-terms/default")
    assert default["text"].startswith("## Condiciones de la reserva") and "{expires_on}" in default["text"]
    assert "{" not in default["rendered"] and "$500.00" in default["rendered"]  # 50 % de 1.000 de ejemplo
    assert default["blocks"][0] == {"type": "heading", "text": "Condiciones de la reserva", "items": None}
    assert default["variables"] == ["business_name", "expires_on", "deposit_amount", "deposit_percent", "total"]
    prev = await o.post("/bookings/settings/quote-terms/preview", {"text": "## Hola\nPara {business_name}\n- a\n- b"},
                        expect=200)
    assert [x["type"] for x in prev["blocks"]] == ["heading", "paragraph", "list"]
    assert prev["blocks"][1]["text"] == "Para Alfa" and prev["blocks"][2]["items"] == ["a", "b"]
    await o.error("POST", "/bookings/settings/quote-terms/preview", 422, "bookings.quote_terms_unknown_variable",
                  json={"text": "{nombre}"})

    # Un negocio en inglés: el default en inglés
    _sql(w, "UPDATE platform.tenants SET default_locale = 'en' WHERE slug = 'tenant-a' RETURNING id")
    assert (await o.get("/bookings/settings/quote-terms/default"))["text"].startswith("## Booking terms")


async def test_condiciones_sin_html(shop):  # noqa: F811
    o = shop.owner
    await o.patch("/bookings/settings", {"quote_terms": "<script>alert(1)</script> <b>{total}</b>"})
    b = await _quoted(shop)
    token = await _link(o, b["id"])
    html = (await (await shop.w.make_client()).get(f"/q/{token}")).text
    assert "<script>alert" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html


# -------------------------------------------------------------------- PDF


async def test_pdf_publico_y_de_la_console(shop):  # noqa: F811
    o, w = shop.owner, shop.w
    b = await _quoted(shop)
    token = await _link(o, b["id"])
    pub = await w.make_client()
    r = await pub.get(f"/q/{token}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == f'inline; filename="{b["code"]}.pdf"'
    assert r.headers["x-robots-tag"] == "noindex, nofollow" and r.headers["cache-control"] == "no-store"
    text = _pdf_text(r.content)
    assert b["code"] in text and "$45.00" in text and "Condiciones de la reserva" in text
    assert "Aceptar la cotización" not in text and "Nota interna secreta" not in text

    # Desde la console: cualquier miembro, cualquier estado menos borrador
    logistics = await shop.as_("logistics@x.test")
    r = await logistics.req("GET", f"/bookings/{b['id']}/pdf", 200)
    assert r.headers["content-type"] == "application/pdf" and b["code"] in _pdf_text(r.content)
    draft = await o.booking([custom("Flete", "5.00")])
    await o.error("GET", f"/bookings/{draft['id']}/pdf", 409, "bookings.pdf_draft")
    await o.to(b["id"], "cancelled")
    r = await o.req("GET", f"/bookings/{b['id']}/pdf", 200)
    assert "Reserva cancelada" in _pdf_text(r.content)
    assert (await pub.get(f"/q/{token}/pdf")).status_code == 404


# ------------------------------------------------------------- permisos


async def test_permisos_de_los_endpoints_nuevos(shop):  # noqa: F811
    o = shop.owner
    b = await _quoted(shop)
    logistics = await shop.as_("logistics@x.test")
    seller = await shop.as_("seller@x.test")
    path = f"/bookings/{b['id']}"
    for method, sub, body in (("POST", "/quote-link", None), ("DELETE", "/quote-link", None), ("POST", "/renew", None),
                              ("POST", "/confirm-with-deposit", {"amount": "1.00", "method": "cash"})):
        await logistics.error(method, path + sub, 403, "auth.forbidden", json=body)
    assert (await logistics.get(path + "/quote-link"))["active"] is False
    await seller.post(path + "/quote-link", expect=200)
    assert (await logistics.get(path + "/quote-link"))["active"] is True
    await seller.req("DELETE", path + "/quote-link", 204)
    await seller.post(path + "/renew", expect=200)
    await seller.error("PATCH", "/bookings/settings", 403, "auth.forbidden", json={"quote_terms": "x"})
    await seller.error("POST", "/bookings/settings/quote-terms/preview", 403, "auth.forbidden", json={"text": "x"})
    assert (await seller.get("/bookings/settings/quote-terms/default"))["text"]
    # Sin sesión: la API de la console no
    anon = await shop.w.make_client()
    r = await anon.get(f"/api/tenants/tenant-a{path}/quote-link")
    assert r.status_code == 401
    # Otro negocio
    ob = await shop.w.as_("owner-b@x.test", "tenant-b")
    other = Api(ob.client, "tenant-a")
    await other.error("GET", path + "/quote-link", 404, "platform.tenant_not_found")
    _ = o


# ------------------------------------------------------------- rate limit


async def test_rate_limit_del_post_publico(shop):  # noqa: F811
    b = await _quoted(shop)
    token = await _link(shop.owner, b["id"])
    pub = await shop.w.make_client()
    for _ in range(quote.accept_limiter.per_token):
        assert (await _accept(pub, token, 1, agree=None)).status_code == 422
    r = await _accept(pub, token, 1)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0 and "Demasiados intentos" in r.text
    assert (await shop.owner.get(f"/bookings/{b['id']}"))["accepted_at"] is None


def test_rate_limit_por_ip_y_ventana():
    now = [0.0]
    lim = quote.AcceptRateLimiter(per_token=3, per_ip=5, window_s=60, clock=lambda: now[0])
    for i in range(5):
        lim.hit(f"token-{i}", "1.1.1.1")  # 5 tokens distintos desde la misma IP
    with pytest.raises(DomainError) as e:
        lim.hit("token-9", "1.1.1.1")
    assert e.value.code == "quote.too_many_attempts" and e.value.status_code == 429
    lim.hit("token-9", "2.2.2.2")  # otra IP sí
    for _ in range(2):
        lim.hit("token-9", "3.3.3.3")
    with pytest.raises(DomainError):
        lim.hit("token-9", "4.4.4.4")  # el token ya tuvo 3
    now[0] = 61
    lim.hit("token-9", "1.1.1.1")  # pasó la ventana


def test_condiciones_sin_vencimiento_omiten_esas_lineas():
    from decimal import Decimal

    from app.modules.bookings import terms as qt

    values = qt.values(business_name="Alfa", expires_on=None, deposit_amount=Decimal(10),
                       deposit_percent=Decimal(50), total=Decimal(20), currency="USD", locale="es")
    out = qt.render(qt.default_terms("es"), values)
    assert "{" not in out and "válida hasta" not in out and "seña de $10.00" in out
