"""Integración contra un S3 de verdad (el emulador moto, con testcontainers): URL firmada, PUT
real, `complete`, procesamiento hasta `ready` y las variantes en el bucket, bajadas con sus URLs."""

import io
import time

import boto3
import httpx
import pytest
from app.core.storage import media_storage
from app.modules.catalog import image_jobs, images
from catalog_helpers import world  # noqa: F401
from images_helpers import jpeg
from PIL import Image

MOTO_IMAGE = "motoserver/moto:5.2.7"  # = compose.dev.yml
BUCKET = "deco-media-test"
ORIGIN = "http://localhost:5173"


@pytest.fixture(scope="module")
def s3_endpoint():
    from testcontainers.core.container import DockerContainer

    with DockerContainer(MOTO_IMAGE).with_exposed_ports(5000) as c:
        endpoint = f"http://{c.get_container_host_ip()}:{c.get_exposed_port(5000)}"
        for _ in range(60):
            try:
                if httpx.get(f"{endpoint}/moto-api/", timeout=1).status_code < 500:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        s3 = boto3.client("s3", endpoint_url=endpoint, region_name="nyc3", aws_access_key_id="test",
                          aws_secret_access_key="test")
        s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "nyc3"})
        s3.put_bucket_cors(Bucket=BUCKET, CORSConfiguration={"CORSRules": [{
            "AllowedMethods": ["PUT", "GET", "HEAD"], "AllowedOrigins": [ORIGIN], "AllowedHeaders": ["Content-Type"],
            "ExposeHeaders": ["ETag"], "MaxAgeSeconds": 3600,
        }]})
        yield endpoint, s3


@pytest.fixture()
def s3(s3_endpoint, app_db, monkeypatch):
    endpoint, client = s3_endpoint
    for k, v in {
        "MEDIA_S3_ENDPOINT": endpoint, "MEDIA_S3_REGION": "nyc3", "MEDIA_S3_BUCKET": BUCKET,
        "MEDIA_S3_ACCESS_KEY_ID": "test", "MEDIA_S3_SECRET_ACCESS_KEY": "test",
    }.items():
        monkeypatch.setenv(k, v)
    from conftest import clear_app_caches

    clear_app_caches()
    queue, deletes = [], []

    async def enqueue_process(tenant_id, image_id):
        queue.append((tenant_id, image_id))

    async def enqueue_delete(tenant_id, prefix):
        deletes.append((tenant_id, prefix))

    monkeypatch.setattr(images, "enqueue_process", enqueue_process)
    monkeypatch.setattr(images, "enqueue_delete", enqueue_delete)
    return client, queue, deletes


async def _http(method: str, url: str, **kw) -> httpx.Response:
    """Lo que haría el navegador, directo contra el bucket."""
    async with httpx.AsyncClient() as c:
        return await c.request(method, url, **kw)


def _keys(client, prefix="t/") -> list[str]:
    return sorted(o["Key"] for o in client.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", []))


async def test_subida_real_hasta_ready(world, s3):  # noqa: F811
    client, queue, deletes = s3
    owner = await world.as_("owner@x.test")
    item = await owner.item("Arco de globos")
    data = jpeg((2600, 1300), orientation=8, gps=True)

    up = await owner.post(f"/items/{item['id']}/images",
                          {"filename": "arco.jpg", "content_type": "image/jpeg", "size_bytes": len(data)})
    # Preflight del navegador (CORS del bucket) y PUT real a la URL firmada.
    pre = await _http("OPTIONS", up["upload_url"], headers={
        "Origin": ORIGIN, "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type",
    })
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == ORIGIN
    r = await _http("PUT", up["upload_url"], content=data, headers={**up["headers"], "Origin": ORIGIN})
    assert r.status_code == 200, r.text

    img = await owner.post(f"/items/{item['id']}/images/{up['image_id']}/complete", expect=200)
    assert img["status"] == "processing"
    ((tid, iid),) = queue
    assert await image_jobs.process_image(tid, iid, media_storage()) == "ready"

    prefix = f"t/{world.ids['a']}/items/{item['id']}/{up['image_id']}/"
    assert _keys(client, prefix) == [f"{prefix}{n}" for n in ("large.webp", "medium.webp", "original", "thumb.webp")]
    assert client.head_object(Bucket=BUCKET, Key=f"{prefix}thumb.webp")["ContentType"] == "image/webp"

    d = await owner.get(f"/items/{item['id']}")
    (ready,) = d["images"]
    assert (ready["width"], ready["height"]) == (1300, 2600)  # orientación 8: gira
    for name, v in ready["variants"].items():
        got = await _http("GET", v["url"], headers={"Origin": ORIGIN})
        assert got.status_code == 200, (name, got.text)
        im = Image.open(io.BytesIO(got.content))
        assert (im.format, im.width, im.height) == ("WEBP", v["width"], v["height"])
        assert len(got.content) == v["bytes"]
        assert len(im.getexif()) == 0
    assert ready["variants"]["large"]["height"] == 2048
    assert (await _http("GET", d["cover"]["url"])).status_code == 200

    # Borrar: la fila al toque, los objetos con el trabajo de borrado.
    await owner.delete(f"/items/{item['id']}/images/{up['image_id']}")
    assert deletes == [(tid, prefix)]
    assert await image_jobs.delete_objects(tid, prefix, media_storage()) == 4
    assert _keys(client, prefix) == []


async def test_complete_con_otro_tamano_borra_el_objeto(world, s3):  # noqa: F811
    client, queue, _ = s3
    owner = await world.as_("owner@x.test")
    item = await owner.item("Mesa")
    up = await owner.post(f"/items/{item['id']}/images", {"content_type": "image/png", "size_bytes": 1000})
    await owner.error("POST", f"/items/{item['id']}/images/{up['image_id']}/complete", 409,
                      "catalog.image_upload_missing")
    r = await _http("PUT", up["upload_url"], content=b"x" * 10, headers=up["headers"])
    assert r.status_code == 200
    key = f"t/{world.ids['a']}/items/{item['id']}/{up['image_id']}/original"
    assert _keys(client, key) == [key]
    await owner.error("POST", f"/items/{item['id']}/images/{up['image_id']}/complete", 409,
                      "catalog.image_upload_mismatch")
    assert _keys(client, key) == []
    assert queue == []
