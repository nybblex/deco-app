"""Helpers de los tests de fotos: imágenes generadas en el momento y un storage en memoria con
los trabajos de Hatchet corriendo en línea."""

import io
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

import pytest
from PIL import Image

RED, BLUE = (220, 20, 20), (20, 20, 220)


def jpeg(size=(400, 200), orientation: int | None = None, gps: bool = False, color=None) -> bytes:
    """Mitad izquierda roja y derecha azul (para ver la rotación)."""
    im = Image.new("RGB", size, color or BLUE)
    if color is None:
        im.paste(RED, (0, 0, size[0] // 2, size[1]))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    if gps:
        exif[0x8825] = {1: "S", 2: (34.0, 36.0, 0.0), 3: "W", 4: (58.0, 22.0, 0.0)}
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90, exif=exif)
    return buf.getvalue()


def png_rgba(size=(300, 200)) -> bytes:
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    im.paste((0, 200, 0, 255), (0, 0, size[0] // 2, size[1]))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def heic(size=(640, 480)) -> bytes:
    import pillow_heif

    pillow_heif.register_heif_opener()
    buf = io.BytesIO()
    Image.new("RGB", size, (250, 200, 0)).save(buf, "HEIF", quality=80)
    return buf.getvalue()


def png_bomb(width: int, height: int) -> bytes:
    """PNG de pocos bytes que dice medir width × height (gris, una fila comprimida)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    idat = zlib.compress(b"\x00" * (width + 1) * 4, 9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def key_from_memory_url(url: str) -> str:
    return unquote(urlsplit(url).netloc + urlsplit(url).path)


@dataclass
class Media:
    """Storage en memoria + cola: `enqueue_*` de la API anotan y `run()` lo procesa como el worker."""

    storage: Any
    processed: list[tuple[UUID, UUID]] = field(default_factory=list)
    deletes: list[tuple[UUID, str]] = field(default_factory=list)
    fail_enqueue: bool = False

    def put(self, upload: dict, data: bytes, content_type: str | None = None) -> str:
        """El PUT del navegador a la URL firmada."""
        key = key_from_memory_url(upload["upload_url"])
        self.storage.upload(key, data, content_type or upload["headers"]["Content-Type"])
        return key

    async def run(self) -> list[str]:
        from app.modules.catalog import image_jobs

        out = []
        while self.processed:
            tid, iid = self.processed.pop(0)
            out.append(await image_jobs.process_image(tid, iid, self.storage))
        while self.deletes:
            tid, prefix = self.deletes.pop(0)
            await image_jobs.delete_objects(tid, prefix, self.storage)
        return out


@pytest.fixture()
def media(app_db, monkeypatch) -> Media:
    from app.core.errors import DomainError
    from app.core.storage import MemoryMediaStorage, set_media_storage
    from app.modules.catalog import images

    m = Media(MemoryMediaStorage())
    set_media_storage(m.storage)

    async def enqueue_process(tenant_id, image_id):
        if m.fail_enqueue:
            raise DomainError("catalog.images_unavailable", status_code=503)
        m.processed.append((tenant_id, image_id))

    async def enqueue_delete(tenant_id, prefix):
        m.deletes.append((tenant_id, prefix))

    monkeypatch.setattr(images, "enqueue_process", enqueue_process)
    monkeypatch.setattr(images, "enqueue_delete", enqueue_delete)
    yield m
    set_media_storage(None)


async def upload(cat, path: str, data: bytes, content_type: str = "image/jpeg", media: Media | None = None,
                 filename: str = "foto.jpg") -> dict:
    """Pedir URL → PUT → complete. Devuelve la imagen que responde `complete`."""
    up = await cat.post(f"{path}/images", {"filename": filename, "content_type": content_type, "size_bytes": len(data)})
    assert media is not None
    media.put(up, data)
    return await cat.post(f"{path}/images/{up['image_id']}/complete", expect=200)
