"""Procesamiento de fotos (sin base ni bucket): imágenes generadas en el test."""

import io

import pytest
from app.modules.catalog.image_processing import VARIANTS, InvalidImage, process
from images_helpers import BLUE, RED, heic, jpeg, png_bomb, png_rgba
from PIL import Image


def _open(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _close(a, b, tol=40) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=False))


def test_jpeg_rotado_por_exif_sale_derecho_y_sin_metadatos():
    # 400×200 con orientación 6 (girar 90° a la derecha para verla): derecha es 200×400 y la
    # mitad izquierda (roja) queda arriba.
    p = process(jpeg((400, 200), orientation=6, gps=True), "image/jpeg")
    assert (p.width, p.height) == (200, 400)
    assert [v.name for v in p.variants] == ["thumb", "medium", "large"]
    for v in p.variants:
        assert v.data[:4] == b"RIFF" and v.data[8:12] == b"WEBP"
        assert b"EXIF" not in v.data and b"XMP " not in v.data and b"ICCP" not in v.data
        im = _open(v.data)
        assert im.format == "WEBP"
        assert (im.width, im.height) == (v.width, v.height)
        assert len(im.getexif()) == 0
    thumb = _open(p.variants[0].data).convert("RGB")
    assert (thumb.width, thumb.height) == (160, 320)
    assert _close(thumb.getpixel((80, 40)), RED)
    assert _close(thumb.getpixel((80, 280)), BLUE)


def test_variantes_por_lado_mayor():
    p = process(jpeg((4000, 3000)), "image/jpeg")
    assert {v.name: (v.width, v.height) for v in p.variants} == {
        "thumb": (320, 240), "medium": (1024, 768), "large": (2048, 1536),
    }
    assert (p.width, p.height) == (4000, 3000)


def test_png_con_transparencia_conserva_alfa():
    p = process(png_rgba((300, 200)), "image/png")
    im = _open(p.variants[0].data)
    assert im.mode == "RGBA"
    assert im.getpixel((10, 10))[3] == 255
    assert im.getpixel((290, 190))[3] == 0


def test_heic():
    p = process(heic((640, 480)), "image/heic")
    assert p.format == "HEIF"
    assert {v.name: (v.width, v.height) for v in p.variants}["thumb"] == (320, 240)
    assert process(heic((64, 48)), "image/heif").width == 64


def test_imagen_chica_no_se_agranda():
    p = process(jpeg((150, 100)), "image/jpeg")
    assert {(v.width, v.height) for v in p.variants} == {(150, 100)}
    assert len(p.variants) == len(VARIANTS)


@pytest.mark.parametrize(("data", "content_type", "code"), [
    (b"esto no es una foto, es texto", "image/jpeg", "catalog.image_invalid"),
    (b"\xff\xd8\xff\xe0" + b"\x00" * 200, "image/jpeg", "catalog.image_invalid"),  # cabecera JPEG y nada más
    (png_rgba(), "image/jpeg", "catalog.image_format_mismatch"),  # dice JPEG y es PNG
    (jpeg(), "image/webp", "catalog.image_format_mismatch"),
    (b"GIF89a" + b"\x00" * 100, "image/png", "catalog.image_invalid"),  # GIF: no soportado
])
def test_archivo_que_no_es_lo_que_dice(data, content_type, code):
    with pytest.raises(InvalidImage) as e:
        process(data, content_type)
    assert e.value.code == code


@pytest.mark.parametrize(("w", "h"), [(10_000, 6_000), (40_000, 40_000)])
def test_bomba_de_pixeles(w, h):
    """60 MP pasa el límite propio (50 MP); 1.600 MP, el de Pillow. Ninguna se decodifica."""
    data = png_bomb(w, h)
    assert len(data) < 200_000
    with pytest.raises(InvalidImage) as e:
        process(data, "image/png")
    assert e.value.code == "catalog.image_too_large"


def test_limite_de_pixeles_configurable():
    with pytest.raises(InvalidImage):
        process(jpeg((400, 200)), "image/jpeg", max_pixels=400 * 200 - 1)
    assert process(jpeg((400, 200)), "image/jpeg", max_pixels=400 * 200).width == 400
