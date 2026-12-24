"""Files in Google Cloud Storage, as the server's own service account (D-111).

Against the stand-in in tests/standins/gcs.py: the token comes from the
metadata server, never from a key; uploads are checked against their MD5;
a bucket's retention refuses deletes and overwrites; the private bucket must
refuse anonymous readers. Nothing here reaches Google.
"""

from __future__ import annotations

import io
import json
import re
import threading
from collections.abc import Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pydantic import ValidationError

from markx.core import gcs as gcs_module
from markx.core.config import Config
from markx.core.gcs import (
    GOOGLE_METADATA_SERVER,
    GOOGLE_STORAGE_API,
    GCSClient,
    GCSError,
    GCSNotFound,
    GCSSettings,
    md5_base64,
)
from markx.core.storage import (
    GCSObjectStore,
    StorageUnavailable,
    StoredFileMissing,
    StoredFileRefused,
    get_private_storage,
    get_public_storage,
    public_url,
)
from markx.ops.health import storage_probe
from tests.standins.gcs import GCSStandIn
from tests.storage.conftest import GCS_BACKUPS, GCS_PRIVATE, GCS_PUBLIC


def _png(size: int = 8) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (size, size), (200, 40, 40)).save(out, format="PNG")
    return out.getvalue()


def _client(standin: GCSStandIn, **overrides: Any) -> GCSClient:
    settings = GCSSettings(api_url=standin.base_url, metadata_url=standin.base_url,
                           connect_timeout=2, read_timeout=5, **overrides)  # fmt: skip
    return GCSClient(settings)


@pytest.fixture
def client(gcs: GCSStandIn) -> Iterator[GCSClient]:
    made = _client(gcs)
    try:
        yield made
    finally:
        made.close()


# -- the token: the server's own account, from the metadata server ----------------------


def test_every_request_carries_the_metadata_servers_token_and_never_a_key(
    gcs: GCSStandIn, client: GCSClient
) -> None:
    client.insert(
        GCS_PRIVATE, "a/b.png", _png(), content_type="image/png", cache_control="no-store"
    )
    assert client.get_object(GCS_PRIVATE, "a/b.png")["size"] == str(len(_png()))
    metadata = [r for r in gcs.requests if r[1].startswith("/computeMetadata/")]
    storage = [r for r in gcs.requests if not r[1].startswith("/computeMetadata/")]
    # One token for both requests (kept until five minutes before it runs out).
    assert len(metadata) == 1
    assert all(authorized for _, _, authorized in storage)


def test_the_metadata_server_is_asked_with_its_header_and_must_answer_with_it(
    gcs: GCSStandIn, client: GCSClient
) -> None:
    # The stand-in, like Google, refuses a token request without the header:
    # a request that works was asked properly.
    assert gcs.metadata_header_required
    with pytest.raises(GCSNotFound):
        client.get_object(GCS_PRIVATE, "missing")

    class NotGoogle(BaseHTTPRequestHandler):
        """Answers like a metadata server, without Google's own header."""

        def do_GET(self) -> None:
            body = json.dumps({"access_token": "a-token-from-somewhere-else", "expires_in": 3600})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_args: Any) -> None:
            pass

    impostor = ThreadingHTTPServer(("127.0.0.1", 0), NotGoogle)
    threading.Thread(target=impostor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{impostor.server_address[1]}"
        fooled = GCSClient(GCSSettings(api_url=gcs.base_url, metadata_url=url))
        sent_before = len(gcs.requests)
        with pytest.raises(GCSError) as refused:
            fooled.get_object(GCS_PRIVATE, "anything")
        assert refused.value.reason == "metadataServerRefused"
        # Its token was never used: nothing reached the storage API.
        assert len(gcs.requests) == sent_before
    finally:
        impostor.shutdown()
        impostor.server_close()


def test_an_expired_token_is_renewed_once_and_the_request_served(
    gcs: GCSStandIn, client: GCSClient
) -> None:
    client.insert(GCS_PRIVATE, "k.png", _png(), content_type="image/png", cache_control="no-store")
    gcs.tokens.clear()  # every token Google gave is no longer valid
    assert client.get_object(GCS_PRIVATE, "k.png")["name"] == "k.png"
    assert len([r for r in gcs.requests if r[1].startswith("/computeMetadata/")]) == 2


def test_an_unreachable_metadata_server_is_an_error_with_a_plain_reason(gcs: GCSStandIn) -> None:
    unreachable = GCSClient(GCSSettings(api_url=gcs.base_url, metadata_url="http://127.0.0.1:9",
                                        connect_timeout=1, retries=0))  # fmt: skip
    with pytest.raises(GCSError) as failed:
        unreachable.get_object(GCS_PRIVATE, "x")
    assert failed.value.reason == "metadataServerUnreachable"
    assert failed.value.retryable


# -- objects ------------------------------------------------------------------------------


def test_objects_round_trip_and_google_checks_the_md5(
    gcs: GCSStandIn, client: GCSClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png()
    made = client.insert(GCS_PRIVATE, "docs/x.png", data, content_type="image/png",
                         cache_control="no-store", metadata={"purpose": "test"})  # fmt: skip
    assert made["md5Hash"] == md5_base64(data)
    got, hashes = client.download(GCS_PRIVATE, "docs/x.png", max_bytes=10_000)
    assert got == data
    assert hashes["md5"] == md5_base64(data)
    assert [o["name"] for o in client.list_objects(GCS_PRIVATE, prefix="docs/")] == ["docs/x.png"]
    client.delete(GCS_PRIVATE, "docs/x.png")
    with pytest.raises(GCSNotFound):
        client.get_object(GCS_PRIVATE, "docs/x.png")
    # Bytes that do not match the MD5 sent with them are refused by Google.
    real = gcs_module.md5_base64
    monkeypatch.setattr(gcs_module, "md5_base64", lambda _data: real(b"other bytes"))
    with pytest.raises(GCSError) as refused:
        client.insert(GCS_PRIVATE, "docs/y.png", data, content_type="image/png",
                      cache_control="no-store")  # fmt: skip
    assert refused.value.status == 400
    with pytest.raises(GCSNotFound):
        client.get_object(GCS_PRIVATE, "docs/y.png")


def test_listing_follows_every_page(gcs: GCSStandIn, client: GCSClient) -> None:
    for i in range(7):
        gcs.put_object(GCS_PRIVATE, f"many/{i:02d}.png", _png())
    names = [o["name"] for o in client.list_objects(GCS_PRIVATE, prefix="many/", max_results=3)]
    assert names == [f"many/{i:02d}.png" for i in range(7)]


def test_a_file_goes_up_in_pieces_and_never_over_an_existing_object(
    gcs: GCSStandIn, client: GCSClient, tmp_path: Path
) -> None:
    path = tmp_path / "set.bin"
    path.write_bytes(bytes(range(256)) * 2500)  # 640,000 bytes: three pieces of 256 KiB
    made, md5 = client.upload_file(GCS_BACKUPS, "sets/1/set.bin", path,
                                   content_type="application/octet-stream", cache_control="no-store",
                                   metadata={"markx-sha256": "abc"}, if_generation_match=0,
                                   chunk_bytes=256 * 1024)  # fmt: skip
    assert md5 == made["md5Hash"] == md5_base64(path.read_bytes())
    assert made["metadata"] == {"markx-sha256": "abc"}
    data, _ = client.download(GCS_BACKUPS, "sets/1/set.bin", max_bytes=1_000_000)
    assert data == path.read_bytes()
    puts = [r for r in gcs.requests if r[0] == "PUT"]
    assert len(puts) == 3
    # Asked never to overwrite: refused, and the object is unchanged.
    with pytest.raises(GCSError) as refused:
        client.upload_file(GCS_BACKUPS, "sets/1/set.bin", path, content_type="x/y",
                           cache_control="no-store", if_generation_match=0)  # fmt: skip
    assert (refused.value.status, refused.value.reason) == (412, "conditionNotMet")


def test_a_lost_piece_is_sent_again_from_where_google_got_to(
    gcs: GCSStandIn, client: GCSClient, tmp_path: Path
) -> None:
    path = tmp_path / "set.bin"
    path.write_bytes(bytes(range(200)) * 3072)  # 614,400 bytes: three pieces
    gcs.fail_next_piece = [503]
    made, md5 = client.upload_file(GCS_BACKUPS, "sets/2/set.bin", path,
                                   content_type="application/octet-stream", cache_control="no-store",
                                   if_generation_match=0, chunk_bytes=256 * 1024)  # fmt: skip
    assert gcs.fail_next_piece == []
    assert md5 == made["md5Hash"] == md5_base64(path.read_bytes())
    data, _ = client.download(GCS_BACKUPS, "sets/2/set.bin", max_bytes=1_000_000)
    assert data == path.read_bytes()


def test_retention_refuses_deletes_and_overwrites_until_it_has_passed(
    gcs: GCSStandIn, tmp_path: Path
) -> None:
    gcs.buckets[GCS_BACKUPS].permissions["server"] |= {"storage.objects.delete"}
    client = _client(gcs)
    client.insert(GCS_BACKUPS, "old.bin", b"\x89PNG\r\n\x1a\n" + b"0" * 10,
                  content_type="application/octet-stream", cache_control="no-store")  # fmt: skip
    found = client.get_object(GCS_BACKUPS, "old.bin")
    assert found["retentionExpirationTime"]
    with pytest.raises(GCSError) as refused:
        client.delete(GCS_BACKUPS, "old.bin")
    assert refused.value.reason == "retentionPolicyNotMet"
    with pytest.raises(GCSError) as overwritten:
        client.insert(GCS_BACKUPS, "old.bin", b"new", content_type="x/y", cache_control="no-store")
    assert overwritten.value.reason == "retentionPolicyNotMet"
    gcs.clock_offset = timedelta(days=45)
    client.delete(GCS_BACKUPS, "old.bin")


def test_permissions_and_anonymous_access_are_asked_of_google(
    gcs: GCSStandIn, client: GCSClient
) -> None:
    asked = ["storage.objects.create", "storage.objects.delete", "storage.buckets.update"]
    assert client.test_permissions(GCS_BACKUPS, asked) == {"storage.objects.create"}
    assert client.test_permissions(GCS_PRIVATE, asked) == {
        "storage.objects.create", "storage.objects.delete",
    }  # fmt: skip
    gcs.put_object(GCS_PRIVATE, "doc.png", _png())
    gcs.put_object(GCS_PUBLIC, "pic.png", _png())
    assert client.anonymous_can(GCS_PRIVATE, "doc.png") is False
    assert client.anonymous_can(GCS_PRIVATE) is False
    assert client.anonymous_can(GCS_PUBLIC, "pic.png") is True


def test_errors_carry_a_status_and_googles_reason_only(gcs: GCSStandIn, client: GCSClient) -> None:
    with pytest.raises(GCSNotFound) as missing:
        client.get_object(GCS_PRIVATE, "private/secret-name.png")
    assert str(missing.value) == "404:notFound"
    with pytest.raises(GCSError) as denied:
        client.get_bucket(GCS_BACKUPS)  # the server's account may not read the bucket's settings
    assert str(denied.value) == "403:forbidden"
    for error in (missing.value, denied.value):
        assert "secret-name" not in repr(error)
        assert "standin-token" not in repr(error)
    assert "standin-token" not in repr(client)


def test_a_passing_outage_is_tried_again_and_a_write_that_could_overwrite_is_not(
    gcs: GCSStandIn, client: GCSClient
) -> None:
    gcs.put_object(GCS_PRIVATE, "r.png", _png())
    gcs.fail_next = [503]
    assert client.get_object(GCS_PRIVATE, "r.png")["name"] == "r.png"
    gcs.fail_next = [503]
    with pytest.raises(GCSError) as failed:
        client.insert(
            GCS_PRIVATE, "w.png", _png(), content_type="image/png", cache_control="no-store"
        )
    assert failed.value.status == 503


# -- the store MarkX's code uses ------------------------------------------------------------


def test_the_api_keeps_its_files_in_google_with_no_key(on_gcs: GCSStandIn) -> None:
    private, public = get_private_storage(), get_public_storage()
    assert isinstance(private, GCSObjectStore)
    assert isinstance(public, GCSObjectStore)
    assert (private.bucket, public.bucket) == (GCS_PRIVATE, GCS_PUBLIC)
    picture = _png(16)
    private.put("seller-documents/1/doc.png", picture, "image/png")
    assert private.get("seller-documents/1/doc.png") == picture
    head = private.head("seller-documents/1/doc.png")
    assert (head.size, head.content_type) == (len(picture), "image/png")
    assert private.exists("seller-documents/1/doc.png")
    private.delete("seller-documents/1/doc.png")
    private.delete("seller-documents/1/doc.png")  # removing what is not there is no error
    assert not private.exists("seller-documents/1/doc.png")
    with pytest.raises(StoredFileMissing):
        private.get("seller-documents/1/doc.png")
    stored = on_gcs.buckets[GCS_PUBLIC]
    public.put("products/p/1.png", picture, "image/png")
    assert stored.live("products/p/1.png").cache_control == "public, max-age=86400"
    private.put("seller-documents/1/doc2.png", picture, "image/png")
    assert (
        on_gcs.buckets[GCS_PRIVATE].live("seller-documents/1/doc2.png").cache_control == "no-store"
    )


def test_the_store_keeps_every_rule_of_the_other_stores(on_gcs: GCSStandIn) -> None:
    private = get_private_storage()
    with pytest.raises(StoredFileRefused):
        private.put("../escape.png", _png(), "image/png")
    with pytest.raises(StoredFileRefused):
        private.put("seller-documents/a.png", b"not a picture", "image/png")
    with pytest.raises(StoredFileRefused):
        private.put("seller-documents/a.pdf", b"%PDF-1.7", "application/pdf")
    # Bytes that changed on the way in do not count as the file.
    private.put("seller-documents/c.png", _png(), "image/png")
    on_gcs.corrupt_downloads = True
    with pytest.raises(StorageUnavailable) as damaged:
        private.get("seller-documents/c.png")
    assert damaged.value.reason == "checksum_mismatch"
    on_gcs.corrupt_downloads = False
    on_gcs.put_object(GCS_PRIVATE, "huge.png", b"\x89PNG\r\n\x1a\n" + b"0" * 30_000_000)
    with pytest.raises(StorageUnavailable) as huge:
        private.get("huge.png")
    assert huge.value.reason == "object_too_large"
    with pytest.raises(StorageUnavailable) as no_link:
        private.signed_url("seller-documents/c.png", expires_in=60)
    assert no_link.value.reason == "signed_links_need_a_key"


def test_the_private_bucket_must_refuse_anonymous_readers(on_gcs: GCSStandIn) -> None:
    private, public = get_private_storage(), get_public_storage()
    assert isinstance(private, GCSObjectStore)
    assert isinstance(public, GCSObjectStore)
    private.put("ops/privacy-canary.png", _png(), "image/png")
    assert private.readable_without_credentials("ops/privacy-canary.png") is False
    public.put("products/p/2.png", _png(), "image/png")
    assert public.readable_without_credentials("products/p/2.png") is True
    on_gcs.buckets[GCS_PRIVATE].public = True
    assert private.readable_without_credentials("ops/privacy-canary.png") is True


def test_readiness_asks_both_google_buckets(on_gcs: GCSStandIn) -> None:
    storage_probe.reset()
    assert storage_probe.state() == "up"
    del on_gcs.buckets[GCS_PUBLIC]
    storage_probe.reset()
    assert storage_probe.state() == "down"
    storage_probe.reset()


def test_pictures_are_served_by_google_from_their_own_host(on_gcs: GCSStandIn,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from markx.core import config as config_module

    monkeypatch.setenv("MARKX_PUBLIC_MEDIA_BASE_URL",
                       f"https://{GCS_PUBLIC}.storage.googleapis.com")  # fmt: skip
    config_module.get_config.cache_clear()
    assert public_url("products/p/1.webp") == (
        f"https://{GCS_PUBLIC}.storage.googleapis.com/products/p/1.webp"
    )


# -- the settings -----------------------------------------------------------------------------


def _google(**overrides: Any) -> dict[str, Any]:
    """A complete production configuration on Google, without any key."""
    from tests.deployment.test_production_config import production

    settings = production(
        file_storage_provider="gcs",
        storage_endpoint_url=None,
        storage_private_bucket="markx-files-284929371615",
        storage_public_bucket="markx-pictures-284929371615",
        public_media_base_url="https://markx-pictures-284929371615.storage.googleapis.com",
    )
    for name in ("storage_access_key_id", "storage_secret_access_key"):
        settings.pop(name, None)
    settings.update(overrides)
    return settings


def test_a_real_server_starts_with_google_and_its_own_account() -> None:
    config = Config(**_google())
    assert config.file_storage_provider == "gcs"
    assert config.gcs_settings.api_url == GOOGLE_STORAGE_API
    assert config.gcs_settings.metadata_url == GOOGLE_METADATA_SERVER


@pytest.mark.parametrize(
    ("overrides", "refusal"),
    [
        ({"storage_access_key_id": "test-only-key"}, "MARKX_STORAGE_ACCESS_KEY_ID must not be set for gcs"),
        ({"storage_secret_access_key": "test-only-secret"}, "MARKX_STORAGE_SECRET_ACCESS_KEY must not be set for gcs"),
        ({"storage_endpoint_url": "https://storage.example"}, "MARKX_STORAGE_ENDPOINT_URL for gcs must be left empty"),
        ({"gcs_metadata_url": "http://metadata.example"}, "MARKX_GCS_METADATA_URL must be left empty"),
        ({"storage_public_bucket": "markx-files-284929371615"}, "two different buckets"),
        ({"public_media_base_url": "https://markx.example"}, "must be on its own domain"),
    ],
)  # fmt: skip
def test_a_real_server_refuses_a_key_or_any_address_but_googles(
    overrides: dict[str, Any], refusal: str
) -> None:
    with pytest.raises(ValidationError) as refused:
        Config(**_google(**overrides))
    assert refusal in str(refused.value)
    assert "test-only-secret" not in str(refused.value)
    assert "test-only-key" not in str(refused.value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"storage_access_key_id": "test-only-key"},
        {"storage_endpoint_url": "https://storage.example"},
        {"gcs_metadata_url": "http://metadata.example"},
        {"gcs_metadata_url": "ftp://metadata.example"},
        {"file_storage_provider": "local"},
    ],
)
def test_each_new_refusal_is_said_in_english_and_amharic(overrides: dict[str, Any]) -> None:
    """The founder's rule for D-111: every new message in English and Amharic."""
    with pytest.raises(ValidationError) as refused:
        Config(**_google(**overrides))
    assert re.search(r" / [^;]*[\u1200-\u137f]", str(refused.value))


def test_a_laptop_may_point_google_at_a_stand_in() -> None:
    config = Config(file_storage_provider="gcs", storage_endpoint_url="http://127.0.0.1:4443",
                    gcs_metadata_url="http://127.0.0.1:4443/", storage_private_bucket="a-docs",
                    storage_public_bucket="a-pictures")  # fmt: skip
    assert config.gcs_settings.api_url == "http://127.0.0.1:4443"
    assert config.gcs_settings.metadata_url == "http://127.0.0.1:4443"
