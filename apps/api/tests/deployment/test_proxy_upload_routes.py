"""Every API route that takes a file passes the production proxy (R17-1, D-111).

nginx allows request bodies of 1 MB (`nginx.conf`) except in one location of
the site template, which allows the largest file MarkX ever stores. The
pre-launch review found two upload routes, a shop's logo and a buyer's gate
photo, missing from that location: behind nginx a photo over about 1 MB was
refused with 413 before the API saw it. This reads the routes from the API
itself, so a new upload route that nobody adds to nginx fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

from markx.core.config import Config
from markx.main import app

REPO_ROOT = Path(__file__).resolve().parents[4]
TEMPLATE = REPO_ROOT / "infra/production/nginx/templates/markx.conf.template"
NGINX_CONF = REPO_ROOT / "infra/production/nginx/nginx.conf"

SAMPLE_ID = "0b6f5c1e-8a39-4d7e-9a43-2f7c0d1e5b11"


def _upload_location() -> tuple[str, str]:
    """The pattern of the location that takes files, and its body limit."""
    text = TEMPLATE.read_text()
    blocks = re.findall(r"location ~ (\^/api/v1/\S+\$) \{(.*?)\n    \}", text, re.DOTALL)
    found = [
        (pattern, limit.group(1))
        for pattern, body in blocks
        if (limit := re.search(r"client_max_body_size (\d+m);", body))
    ]
    assert len(found) == 1, "exactly one location in the site template takes files"
    return found[0]


def _upload_paths() -> list[str]:
    """Every operation that takes a file: its request body is a multipart
    form (every other MarkX request body is JSON). Read from the API's own
    description, which lists every route by its full path."""
    paths = app.openapi()["paths"]
    return sorted(
        re.sub(r"\{[^}]+\}", SAMPLE_ID, path)
        for path, operations in paths.items()
        for operation in operations.values()
        if "multipart/form-data" in operation.get("requestBody", {}).get("content", {})
    )


def test_every_upload_route_of_the_api_passes_the_proxys_upload_location() -> None:
    pattern, _ = _upload_location()
    paths = _upload_paths()
    # The eleven routes that take a file today: the two R17-1 found among
    # them, a shop's product suggestion, which carries its photos since
    # D-113 (a product is shown only with a photo), a shop's own listing
    # with its photos and another photo of it, since D-114, and the file a
    # digital listing sells, since D-115.
    assert len(paths) == 11, paths
    assert f"/api/v1/seller/{SAMPLE_ID}/store/logo" in paths
    assert f"/api/v1/me/addresses/{SAMPLE_ID}/gate-photo" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/product-proposals" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings/{SAMPLE_ID}/photos" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings/{SAMPLE_ID}/digital-file" in paths
    missing = [path for path in paths if not re.fullmatch(pattern, path)]
    assert missing == [], f"upload routes nginx would refuse above 1 MB: {missing}"


def test_a_logo_and_a_gate_photo_may_be_as_large_as_the_largest_file_markx_stores() -> None:
    pattern, limit = _upload_location()
    largest = Config.model_fields["storage_max_object_bytes"].default
    assert isinstance(largest, int)
    # The form's own bytes (boundaries, headers) on top of the largest object.
    assert int(limit.removesuffix("m")) * 1_000_000 > largest
    # The same limit as every other upload (R17-1): "the same size limit MarkX allows".
    for route in (
        f"seller/{SAMPLE_ID}/store/logo",
        f"me/addresses/{SAMPLE_ID}/gate-photo",
        f"seller/{SAMPLE_ID}/product-proposals",
    ):
        assert re.fullmatch(pattern, f"/api/v1/{route}"), route
    # Every other request keeps the 1 MB limit.
    assert re.search(r"client_max_body_size 1m;", NGINX_CONF.read_text())
    for json_path in ("/api/v1/auth/otp/request", f"/api/v1/me/addresses/{SAMPLE_ID}",
                      "/api/v1/checkout", f"/api/v1/seller/{SAMPLE_ID}/store"):  # fmt: skip
        assert not re.fullmatch(pattern, json_path), json_path


# -- D-133 -------------------------------------------------------------------------------------


def _location(opening: str) -> str:
    text = TEMPLATE.read_text()
    assert text.count(f"location {opening} {{") == 1, opening
    return text.split(f"location {opening} {{", 1)[1].split("\n    }", 1)[0]


def test_waiting_for_telegram_uses_up_nobodys_tries_to_sign_in() -> None:
    """Three people waiting behind one carrier address asked more often than
    the sign-in location allows an address."""
    waiting = _location("= /api/v1/auth/telegram/sign-in/check")
    assert "zone=markx_requests " in waiting
    assert "markx_signin" not in waiting
    assert "zone=markx_signin " in _location("^~ /api/v1/auth/")
    assert "/api/v1/auth/telegram/sign-in/check" in app.openapi()["paths"]


def test_files_on_their_way_wait_on_the_disk_and_are_few_at_once() -> None:
    compose = (REPO_ROOT / "infra/production/compose.yaml").read_text()
    folder = re.search(r"client_body_temp_path (\S+);", NGINX_CONF.read_text())
    assert folder is not None
    volume = re.search(r"- (\S+):(/var/cache/nginx)$", compose, re.MULTILINE)
    assert volume is not None
    assert folder.group(1).startswith(volume.group(2) + "/")
    assert f"\n  {volume.group(1)}:" in compose.split("\nvolumes:\n")[1]
    pattern, limit = _upload_location()
    takes_files = _location(f"~ {pattern}")
    at_once = re.search(r"limit_conn markx_uploads (\d+);", takes_files)
    assert at_once is not None
    # What the API could be given at the same moment stays well within a
    # server's memory for it (`launch.sh`: 512 MB and as much of swap).
    assert int(at_once.group(1)) * int(limit.removesuffix("m")) <= 300
    assert "limit_conn markx_uploads_of_one 6;" in takes_files
    # A location's own limits replace the site's: it names that one again.
    assert "limit_conn markx_connections 192;" in takes_files


def test_an_orders_own_link_is_not_written_into_the_error_log() -> None:
    for opening in ("^~ /api/v1/track/", "~ ^/(am|en)/track/"):
        assert "error_log /dev/stderr crit;" in _location(opening)
    assert "$request_uri" not in NGINX_CONF.read_text()
    assert "$args" not in NGINX_CONF.read_text()
