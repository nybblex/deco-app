"""Cálculo de logística (función pura, sin base): líneas por zona y franja, bordes de las franjas,
cruce de medianoche, superposición y vencimiento de la cotización."""

from datetime import UTC, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from app.modules.bookings import logistics as lg
from app.modules.bookings.service import quote_expiry

D = Decimal
SV = ZoneInfo("America/El_Salvador")


def _zone(name="Santa Tecla", out="35", back="35", setup="40", teardown="15") -> lg.ZoneRates:
    return lg.ZoneRates(name, {"transport_out": D(out), "transport_back": D(back), "setup": D(setup),
                               "teardown": D(teardown)})


def _band(name, start, end, extra="15", **per_concept) -> lg.Band:
    extras = {c: D(per_concept.get(c, extra)) for c in lg.CONCEPTS}
    return lg.Band(name, start, end, extras)


NOCTURNO = _band("Nocturno", time(19), time(0), "15")
MADRUGADA = _band("Madrugada", time(0), time(6), "30")
BANDS = [NOCTURNO, MADRUGADA]


def _describe(kind, concept, name):
    return f"{kind}:{concept}:{name}"


def _calc(zone, bands, setup: time, pickup: time):
    return [(g.kind, g.concept, g.unit_price) for g in lg.compute(zone, bands, setup, pickup, _describe)]


def test_ejemplo_de_la_verificacion():
    """Santa Tecla, montaje 20:00 y retiro 01:00: ida 35 + 15, montaje 40 + 15, vuelta 35 + 30,
    desmontaje 15 + 30."""
    lines = _calc(_zone(), BANDS, time(20), time(1))
    assert lines == [
        ("logistics", "transport_out", D(35)), ("logistics_surcharge", "transport_out", D(15)),
        ("logistics", "setup", D(40)), ("logistics_surcharge", "setup", D(15)),
        ("logistics", "transport_back", D(35)), ("logistics_surcharge", "transport_back", D(30)),
        ("logistics", "teardown", D(15)), ("logistics_surcharge", "teardown", D(30)),
    ]
    assert sum(price for *_, price in lines) == D(215)


def test_sin_zona_no_hay_lineas():
    assert _calc(None, BANDS, time(20), time(1)) == []


def test_precio_en_cero_no_genera_linea_pero_el_recargo_si():
    zone = _zone(out="0", back="0", setup="40", teardown="0")
    assert _calc(zone, BANDS, time(10), time(12)) == [("logistics", "setup", D(40))]
    assert _calc(zone, BANDS, time(20), time(12)) == [
        ("logistics_surcharge", "transport_out", D(15)), ("logistics", "setup", D(40)),
        ("logistics_surcharge", "setup", D(15)),
    ]


def test_extra_en_cero_no_genera_recargo():
    band = _band("Nocturno", time(19), time(0), "0", setup="10")
    assert _calc(_zone(), [band], time(20), time(23)) == [
        ("logistics", "transport_out", D(35)), ("logistics", "setup", D(40)),
        ("logistics_surcharge", "setup", D(10)), ("logistics", "transport_back", D(35)),
        ("logistics", "teardown", D(15)),
    ]


@pytest.mark.parametrize(("at", "expected"), [
    (time(18, 59, 59), None),
    (time(19), "Nocturno"),  # el inicio entra
    (time(23, 59, 59), "Nocturno"),
    (time(0), "Madrugada"),  # 00:00 es de Madrugada, no de Nocturno (fin excluido)
    (time(5, 59), "Madrugada"),
    (time(5, 59, 59), "Madrugada"),
    (time(6), None),  # el fin no entra
    (time(12), None),
])
def test_bordes_de_las_franjas(at, expected):
    hits = [b.name for b in BANDS if lg.in_band(at, b.start, b.end)]
    assert hits == ([expected] if expected else [])


def test_franja_que_cruza_la_medianoche():
    band = _band("Noche larga", time(22), time(6))
    assert lg.in_band(time(22), band.start, band.end)
    assert lg.in_band(time(3), band.start, band.end)
    assert not lg.in_band(time(6), band.start, band.end)
    assert not lg.in_band(time(21, 59), band.start, band.end)
    lines = _calc(_zone(), [band], time(23, 30), time(2))
    assert [k for k, *_ in lines].count("logistics_surcharge") == 4


def test_usa_la_hora_local_de_un_datetime():
    # 02:00 UTC = 20:00 del día anterior en El Salvador: cae en Nocturno
    setup = datetime(2030, 5, 5, 2, 0, tzinfo=UTC).astimezone(SV)
    lines = lg.compute(_zone(), BANDS, setup, setup, _describe)
    assert ("logistics_surcharge", "setup") in [(g.kind, g.concept) for g in lines]


def test_descripciones_en_el_idioma_del_negocio():
    es = lg.compute(_zone(), BANDS, time(20), time(1), lg.describer("es"))
    assert es[0].description == "Transporte de ida — Santa Tecla"
    assert es[3].description == "Recargo horario montaje (Nocturno)"
    en = lg.compute(_zone(), BANDS, time(20), time(1), lg.describer("en"))
    assert en[0].description == "Delivery — Santa Tecla"


@pytest.mark.parametrize(("a", "b", "overlap"), [
    ((time(19), time(0)), (time(0), time(6)), False),  # se tocan en 00:00
    ((time(8), time(12)), (time(12), time(14)), False),
    ((time(8), time(12)), (time(11, 59), time(14)), True),
    ((time(8), time(12)), (time(9), time(10)), True),  # contenida
    ((time(22), time(6)), (time(5), time(7)), True),  # cruza la medianoche, se pisa a la mañana
    ((time(22), time(6)), (time(23), time(1)), True),  # las dos cruzan
    ((time(22), time(6)), (time(6), time(22)), False),  # complementarias
    ((time(19), time(0)), (time(23), time(2)), True),
    ((time(19), time(0)), (time(0), time(19)), False),
])
def test_superposicion(a, b, overlap):
    assert lg.bands_overlap(a, b) is overlap
    assert lg.bands_overlap(b, a) is overlap


def test_vencimiento_en_la_zona_del_negocio():
    # 20:00 en El Salvador del 4 de mayo = 02:00 UTC del 5: "hoy" para el negocio es el 4
    now = datetime(2030, 5, 5, 2, 0, tzinfo=UTC)
    assert quote_expiry(now, SV, 3).isoformat() == "2030-05-07T23:59:59-06:00"
    # El mismo instante en Tokio ya es el 5 (11:00): vence el 8 a la noche, hora de Tokio
    tokyo = ZoneInfo("Asia/Tokyo")
    assert quote_expiry(now, tokyo, 3).isoformat() == "2030-05-08T23:59:59+09:00"
    assert quote_expiry(now, SV, 1).isoformat() == "2030-05-05T23:59:59-06:00"
