"""Almacenamiento de archivos (Spaces / S3) detrás de una interfaz: `MediaStorage`.

- `S3MediaStorage`: la real (boto3 para las operaciones del servidor, en un thread).
- `MemoryMediaStorage`: en memoria, para tests unitarios.

Las URLs firmadas (SigV4 por query) se calculan acá y no con boto3: hace falta fijar la hora de
la firma para que las URLs de lectura sean estables (todas las firmas de la misma hora dan la
misma URL y el navegador puede cachear). Firmar es local (sin red): sirve para listados grandes.

Las URLs usan path-style (`{endpoint}/{bucket}/{key}`), que Spaces y el emulador local aceptan.
"""

import asyncio
import hashlib
import hmac
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

from app.core.config import get_settings


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int
    content_type: str | None
    last_modified: datetime


class MediaStorage(Protocol):
    def presign_put(self, key: str, content_type: str, expires: timedelta) -> tuple[str, dict[str, str], datetime]:
        """URL de subida (PUT) con `Content-Type` fijo: (url, headers que el cliente tiene que
        mandar, vencimiento)."""
        ...

    def presign_get(self, key: str, signed_at: datetime, expires: timedelta) -> str:
        """URL de lectura firmada con la hora `signed_at` (misma hora → misma URL)."""
        ...

    async def head(self, key: str) -> ObjectInfo | None: ...

    async def get(self, key: str) -> bytes: ...

    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def delete(self, keys: Iterable[str]) -> int: ...

    async def list(self, prefix: str) -> list[ObjectInfo]: ...


async def delete_prefix(storage: MediaStorage, prefix: str) -> int:
    """Borra todos los objetos bajo `prefix` (que tiene que terminar en `/`)."""
    if not prefix.endswith("/"):
        raise ValueError(f"prefix must end with '/': {prefix!r}")
    return await storage.delete([o.key for o in await storage.list(prefix)])


# ------------------------------------------------------------------------- SigV4


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def presign_url(
    *, method: str, endpoint: str, bucket: str, key: str, region: str, access_key: str, secret_key: str,
    signed_at: datetime, expires: timedelta, headers: dict[str, str] | None = None,
) -> str:
    """URL prefirmada SigV4 (query string, payload sin firmar), path-style. `headers` firmados:
    el cliente tiene que mandarlos con el mismo valor."""
    u = urlsplit(endpoint)
    host = u.netloc
    path = f"{u.path.rstrip('/')}/{quote(bucket, safe='')}/{quote(key, safe='/~')}"
    amz_date = signed_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    scope = f"{amz_date[:8]}/{region}/s3/aws4_request"
    signed = {"host": host} | {k.lower(): " ".join(v.split()) for k, v in (headers or {}).items()}
    signed_headers = ";".join(sorted(signed))
    query = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(int(expires.total_seconds())),
        "X-Amz-SignedHeaders": signed_headers,
    }
    canonical_query = "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(query.items()))
    canonical_request = "\n".join([
        method, path, canonical_query, "".join(f"{k}:{signed[k]}\n" for k in sorted(signed)), signed_headers,
        "UNSIGNED-PAYLOAD",
    ])
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest(),
    ])
    k = _hmac(f"AWS4{secret_key}".encode(), amz_date[:8])
    for part in (region, "s3", "aws4_request"):
        k = _hmac(k, part)
    signature = hmac.new(k, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return f"{u.scheme}://{host}{path}?{canonical_query}&X-Amz-Signature={signature}"


# ---------------------------------------------------------------------------- S3


class S3MediaStorage:
    def __init__(
        self, *, endpoint: str, region: str, bucket: str, access_key: str, secret_key: str,
        public_endpoint: str | None = None,
    ) -> None:
        import boto3
        from botocore.config import Config

        self.endpoint = endpoint.rstrip("/")
        self.public_endpoint = (public_endpoint or endpoint).rstrip("/")
        self.region = region
        self.bucket = bucket
        self._access_key = access_key
        self._secret_key = secret_key
        self._client = boto3.client(
            "s3", endpoint_url=self.endpoint, region_name=region, aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(
                s3={"addressing_style": "path"}, signature_version="s3v4",
                retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=30,
                # Spaces no acepta los checksums CRC nuevos de boto3 en todas las operaciones.
                request_checksum_calculation="when_required", response_checksum_validation="when_required",
            ),
        )

    def _presign(self, method: str, key: str, signed_at: datetime, expires: timedelta, headers=None) -> str:
        return presign_url(
            method=method, endpoint=self.public_endpoint, bucket=self.bucket, key=key, region=self.region,
            access_key=self._access_key, secret_key=self._secret_key, signed_at=signed_at, expires=expires,
            headers=headers,
        )

    def presign_put(self, key: str, content_type: str, expires: timedelta) -> tuple[str, dict[str, str], datetime]:
        now = datetime.now(UTC).replace(microsecond=0)
        headers = {"Content-Type": content_type}
        return self._presign("PUT", key, now, expires, headers), headers, now + expires

    def presign_get(self, key: str, signed_at: datetime, expires: timedelta) -> str:
        return self._presign("GET", key, signed_at, expires)

    async def head(self, key: str) -> ObjectInfo | None:
        from botocore.exceptions import ClientError

        try:
            r = await asyncio.to_thread(self._client.head_object, Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return ObjectInfo(key, int(r["ContentLength"]), r.get("ContentType"), r["LastModified"])

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            return self._client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

        return await asyncio.to_thread(_get)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object, Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
        )

    async def delete(self, keys: Iterable[str]) -> int:
        keys = list(keys)
        for i in range(0, len(keys), 1000):
            chunk = [{"Key": k} for k in keys[i:i + 1000]]
            await asyncio.to_thread(
                self._client.delete_objects, Bucket=self.bucket, Delete={"Objects": chunk, "Quiet": True},
            )
        return len(keys)

    async def list(self, prefix: str) -> list[ObjectInfo]:
        def _list() -> list[ObjectInfo]:
            out = []
            for page in self._client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
                out += [ObjectInfo(o["Key"], int(o["Size"]), None, o["LastModified"]) for o in page.get("Contents", [])]
            return out

        return await asyncio.to_thread(_list)


# ------------------------------------------------------------------------ memoria


@dataclass
class _Obj:
    data: bytes
    content_type: str | None
    last_modified: datetime


@dataclass
class MemoryMediaStorage:
    """Para tests: un dict. Las URLs son `memory://{key}?put|get&...` (no se pueden bajar)."""

    objects: dict[str, _Obj] = field(default_factory=dict)
    bucket: str = "memory"

    def presign_put(self, key: str, content_type: str, expires: timedelta) -> tuple[str, dict[str, str], datetime]:
        now = datetime.now(UTC).replace(microsecond=0)
        return f"memory://{key}?put&ct={quote(content_type)}", {"Content-Type": content_type}, now + expires

    def presign_get(self, key: str, signed_at: datetime, expires: timedelta) -> str:
        return f"memory://{key}?get&at={signed_at.astimezone(UTC):%Y%m%dT%H%M%SZ}&exp={int(expires.total_seconds())}"

    def upload(self, key: str, data: bytes, content_type: str | None, age: timedelta = timedelta(0)) -> None:
        """Lo que haría el navegador con la URL firmada (o un objeto viejo, con `age`)."""
        self.objects[key] = _Obj(data, content_type, datetime.now(UTC) - age)

    async def head(self, key: str) -> ObjectInfo | None:
        o = self.objects.get(key)
        return ObjectInfo(key, len(o.data), o.content_type, o.last_modified) if o else None

    async def get(self, key: str) -> bytes:
        return self.objects[key].data

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.upload(key, data, content_type)

    async def delete(self, keys: Iterable[str]) -> int:
        n = 0
        for k in keys:
            n += self.objects.pop(k, None) is not None
        return n

    async def list(self, prefix: str) -> list[ObjectInfo]:
        return [
            ObjectInfo(k, len(o.data), o.content_type, o.last_modified)
            for k, o in sorted(self.objects.items()) if k.startswith(prefix)
        ]


# ------------------------------------------------------------------- de la app

_override: Any = None


def set_media_storage(storage: MediaStorage | None) -> None:
    """Solo tests: reemplaza el storage de la app (None = volver al de la configuración)."""
    global _override
    _override = storage


@lru_cache
def _configured() -> S3MediaStorage:
    s = get_settings()
    assert s.media_s3_endpoint and s.media_s3_bucket and s.media_s3_access_key_id and s.media_s3_secret_access_key
    return S3MediaStorage(
        endpoint=s.media_s3_endpoint, region=s.media_s3_region, bucket=s.media_s3_bucket,
        access_key=s.media_s3_access_key_id, secret_key=s.media_s3_secret_access_key,
        public_endpoint=s.media_s3_public_endpoint,
    )


def media_storage() -> MediaStorage | None:
    """El storage de la app, o None si no está configurado (MEDIA_S3_*)."""
    if _override is not None:
        return _override
    return _configured() if get_settings().media_configured else None
