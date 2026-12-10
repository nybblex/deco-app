"""Procesamiento de una foto del catálogo (lo corre el worker, en un thread): de los bytes del
original a las variantes WebP.

- El formato real sale del contenido (Pillow), no del que declaró el cliente: si no coinciden,
  o no es una imagen soportada, la foto queda `failed` (sin reintento).
- Límite de píxeles antes de decodificar (bombas de descompresión).
- Orientación EXIF aplicada; las variantes salen sin metadatos (ni EXIF, ni GPS, ni XMP). Si
  trae un perfil ICC RGB, se convierte a sRGB antes de descartarlo.
- Variantes por lado mayor, sin agrandar nunca: una foto chica sale igual en las tres.
"""

import io
from dataclasses import dataclass

import pillow_heif
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

pillow_heif.register_heif_opener()

VARIANTS: dict[str, int] = {"thumb": 320, "medium": 1024, "large": 2048}
# 50 MP: entra una foto de 48 MP de un celular; más que eso, `catalog.image_too_large`.
MAX_PIXELS = 50_000_000
WEBP_QUALITY = 82

# content_type declarado → formato de Pillow
FORMATS = {
    "image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP", "image/heic": "HEIF", "image/heif": "HEIF",
}

_EXIF_ORIENTATION = 0x0112
_SWAPS_AXES = {5, 6, 7, 8}  # rotaciones de 90°/270°


class InvalidImage(Exception):
    """La imagen no sirve (no reintentar). `code` es la clave i18n que queda en `error_code`."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Variant:
    name: str
    data: bytes
    width: int
    height: int


@dataclass(frozen=True)
class Processed:
    width: int  # del original, ya orientado
    height: int
    format: str
    variants: list[Variant]


def _fit(size: tuple[int, int], max_side: int) -> tuple[int, int]:
    w, h = size
    scale = min(1.0, max_side / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


def _to_srgb(im: Image.Image) -> Image.Image:
    icc = im.info.get("icc_profile")
    if not icc or im.mode not in ("RGB", "RGBA"):
        return im
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        return ImageCms.profileToProfile(im, src, ImageCms.createProfile("sRGB"), outputMode=im.mode) or im
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im  # perfil roto: se usa tal cual


def _has_alpha(im: Image.Image) -> bool:
    return im.mode in ("RGBA", "LA", "PA", "RGBa", "La") or (im.mode == "P" and "transparency" in im.info)


def process(data: bytes, content_type: str, max_pixels: int = MAX_PIXELS) -> Processed:
    expected = FORMATS.get(content_type)
    if expected is None:
        raise InvalidImage("catalog.image_format_mismatch")
    try:
        im = Image.open(io.BytesIO(data), formats=sorted(set(FORMATS.values())))
    except Image.DecompressionBombError:
        raise InvalidImage("catalog.image_too_large") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise InvalidImage("catalog.image_invalid") from None
    with im:
        if im.format != expected:
            raise InvalidImage("catalog.image_format_mismatch")
        w, h = im.size
        if w * h > max_pixels:
            raise InvalidImage("catalog.image_too_large")
        try:
            orientation = im.getexif().get(_EXIF_ORIENTATION, 1)
        except Exception:  # noqa: BLE001  (EXIF roto: se ignora)
            orientation = 1
        width, height = (h, w) if orientation in _SWAPS_AXES else (w, h)
        try:
            if im.format == "JPEG":
                # Decodifica directo a 1/2, 1/4 u 1/8 si alcanza para la variante más grande.
                lw, lh = _fit((w, h), VARIANTS["large"])
                im.draft(None, (lw, lh))
            im.load()
            base = ImageOps.exif_transpose(im)
            base = base.convert("RGBA" if _has_alpha(base) else "RGB") if base.mode not in ("RGB", "RGBA") else base
            base = _to_srgb(base)
            variants = []
            current = base
            for name, side in sorted(VARIANTS.items(), key=lambda kv: -kv[1]):
                size = _fit((width, height), side)
                if current.size != size:
                    current = current.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
                current.info.clear()  # sin EXIF/XMP/ICC
                buf = io.BytesIO()
                current.save(buf, "WEBP", quality=WEBP_QUALITY, method=4, exif=b"", xmp=b"")
                variants.append(Variant(name, buf.getvalue(), *size))
        except Image.DecompressionBombError:
            raise InvalidImage("catalog.image_too_large") from None
        except MemoryError:
            raise InvalidImage("catalog.image_too_large") from None
        except (OSError, ValueError, SyntaxError, EOFError):
            raise InvalidImage("catalog.image_invalid") from None
    variants.sort(key=lambda v: VARIANTS[v.name])
    return Processed(width, height, expected, variants)
