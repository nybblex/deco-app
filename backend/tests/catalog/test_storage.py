"""Firma de URLs (SigV4 propia) contra la de botocore, y el storage en memoria."""

from datetime import UTC, datetime, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import boto3
import pytest
from app.core.storage import (
    MemoryMediaStorage,
    S3MediaStorage,
    delete_prefix,
    presign_url,
)
from app.modules.catalog.images import URL_TTL, signing_hour
from botocore.config import Config

AT = datetime(2026, 12, 10, 14, 0, 0, tzinfo=UTC)
CREDS = {"access_key": "AKIAEXAMPLE", "secret_key": "secreto/de+prueba"}


def _botocore(method: str, endpoint: str, key: str, expires: int, **params) -> str:
    client = boto3.client(
        "s3", endpoint_url=endpoint, region_name="nyc3", aws_access_key_id=CREDS["access_key"],
        aws_secret_access_key=CREDS["secret_key"], config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )
    with mock.patch("botocore.auth.get_current_datetime", return_value=AT.replace(tzinfo=None)):
        return client.generate_presigned_url(
            "put_object" if method == "PUT" else "get_object",
            Params={"Bucket": "media-bucket", "Key": key, **params}, ExpiresIn=expires,
        )


def _parts(url: str):
    u = urlsplit(url)
    return u.scheme, u.netloc, u.path, {k: v[0] for k, v in parse_qs(u.query).items()}


@pytest.mark.parametrize("endpoint", ["https://nyc3.digitaloceanspaces.com", "http://localhost:9000"])
@pytest.mark.parametrize("key", ["t/1/items/2/3/large.webp", "t/a b/ñ+x/original"])
def test_get_firmado_igual_que_botocore(endpoint, key):
    ours = presign_url(
        method="GET", endpoint=endpoint, bucket="media-bucket", key=key, region="nyc3", signed_at=AT,
        expires=timedelta(hours=2), **CREDS,
    )
    assert _parts(ours) == _parts(_botocore("GET", endpoint, key, 7200))


def test_put_con_content_type_igual_que_botocore():
    ours = presign_url(
        method="PUT", endpoint="https://nyc3.digitaloceanspaces.com", bucket="media-bucket", key="t/x/original",
        region="nyc3", signed_at=AT, expires=timedelta(minutes=15), headers={"Content-Type": "image/jpeg"}, **CREDS,
    )
    theirs = _botocore("PUT", "https://nyc3.digitaloceanspaces.com", "t/x/original", 900, ContentType="image/jpeg")
    assert _parts(ours) == _parts(theirs)
    assert _parts(ours)[3]["X-Amz-SignedHeaders"] == "content-type;host"


def test_urls_de_lectura_estables_dentro_de_la_hora():
    s3 = S3MediaStorage(endpoint="https://nyc3.digitaloceanspaces.com", region="nyc3", bucket="b", **CREDS)
    urls = {
        s3.presign_get("k", signing_hour(AT + timedelta(minutes=m, seconds=7)), timedelta(hours=2)) for m in (0, 17, 59)
    }
    assert len(urls) == 1
    assert s3.presign_get("k", signing_hour(AT + timedelta(minutes=60)), timedelta(hours=2)) not in urls
    # Firmada a la hora en punto con 2 h: vence entre 1 y 2 h después de pedirla.
    assert signing_hour(AT + timedelta(minutes=59, seconds=59)) == AT
    assert URL_TTL == timedelta(hours=2)


def test_public_endpoint_para_el_navegador():
    s3 = S3MediaStorage(
        endpoint="http://s3:5000", public_endpoint="http://localhost:9000", region="nyc3", bucket="b", **CREDS,
    )
    url, headers, expires_at = s3.presign_put("t/x/original", "image/png", timedelta(minutes=15))
    assert url.startswith("http://localhost:9000/b/t/x/original?")
    assert headers == {"Content-Type": "image/png"}
    assert timedelta(minutes=14) < expires_at - datetime.now(UTC) <= timedelta(minutes=15)


async def test_memoria_y_delete_prefix():
    m = MemoryMediaStorage()
    m.upload("t/a/1/original", b"x", "image/png")
    m.upload("t/a/1/thumb.webp", b"yy", "image/webp")
    m.upload("t/a/10/original", b"z", "image/png")
    assert (await m.head("t/a/1/thumb.webp")).size == 2
    assert await delete_prefix(m, "t/a/1/") == 2
    assert list(m.objects) == ["t/a/10/original"]
    with pytest.raises(ValueError):
        await delete_prefix(m, "t/a/1")
