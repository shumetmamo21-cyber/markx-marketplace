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
from markx.core.settings_store import SETTINGS
from markx.core.uploads import AT_ONCE, LARGE_BYTES, is_large
from markx.main import app
from tests.conftest import ApiClient

REPO_ROOT = Path(__file__).resolve().parents[4]
TEMPLATE = REPO_ROOT / "infra/production/nginx/templates/markx.conf.template"
NGINX_CONF = REPO_ROOT / "infra/production/nginx/nginx.conf"

SAMPLE_ID = "0b6f5c1e-8a39-4d7e-9a43-2f7c0d1e5b11"


def _upload_locations() -> list[tuple[str, str]]:
    """The patterns of the locations that take files, and their body limits: the photos of
    a shop's papers (D-156), then every other file, and a guest's photo of a problem (D-176)."""
    text = TEMPLATE.read_text()
    blocks = re.findall(r"location ~ (\^/api/v1/\S+\$) \{(.*?)\n    \}", text, re.DOTALL)
    found = [
        (pattern, limit.group(1))
        for pattern, body in blocks
        if (limit := re.search(r"client_max_body_size (\d+m);", body))
    ]
    assert len(found) == 3, "exactly three locations in the site template take files"
    return found


def _upload_location() -> tuple[str, str]:
    """The one that takes every file but a paper and a guest's photo."""
    return _upload_locations()[1]


PAPER = f"/api/v1/seller/{SAMPLE_ID}/documents"
GUESTS_PHOTO = f"/api/v1/track/{SAMPLE_ID}/seller-orders/{SAMPLE_ID}/problem/photos"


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
    patterns = [pattern for pattern, _ in _upload_locations()]
    paths = _upload_paths()
    # The thirteen routes that take a file today: the two R17-1 found among
    # them, a shop's product suggestion, which carries its photos since
    # D-113 (a product is shown only with a photo), a shop's own listing
    # with its photos and another photo of it, since D-114, and the file a
    # digital listing sells, since D-115; and a guest's photo of a problem, since D-176,
    # and what a page inside Telegram sends to its reader's own chat, since D-202.
    assert len(paths) == 13, paths
    assert "/api/v1/telegram-app/send-file" in paths
    assert GUESTS_PHOTO in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/store/logo" in paths
    assert f"/api/v1/me/addresses/{SAMPLE_ID}/gate-photo" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/product-proposals" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings/{SAMPLE_ID}/photos" in paths
    assert f"/api/v1/seller/{SAMPLE_ID}/listings/{SAMPLE_ID}/digital-file" in paths
    assert [bool(re.fullmatch(pattern, PAPER)) for pattern in patterns] == [True, False, False]
    assert PAPER in paths
    missing = [path for path in paths if not any(re.fullmatch(one, path) for one in patterns)]
    assert missing == [], f"upload routes nginx would refuse above 1 MB: {missing}"


def test_a_guests_photo_of_a_problem_is_taken_like_every_other_photo() -> None:
    """D-176: nginx looks at no other pattern once an address begins like an order's own link, so
    its place is inside that one, which writes nothing of the link into the error log."""
    links = TEMPLATE.read_text().split("location ^~ /api/v1/track/ {", 1)[1].split("\n    }", 1)[0]
    pattern, limit = _upload_locations()[2]
    assert re.fullmatch(pattern, GUESTS_PHOTO)
    assert not re.fullmatch(pattern, GUESTS_PHOTO.removesuffix("/photos"))
    assert limit == _upload_location()[1]
    inside = links.split(f"location ~ {pattern} {{", 1)[1].split("\n        }", 1)[0]
    assert "error_log" not in inside
    others = _location(f"~ {_upload_location()[0]}")
    for one in re.findall(r"(?:limit_\w+|client_\w+) [^;]+;", others):
        assert one in inside, one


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
                      "/api/v1/checkout", f"/api/v1/seller/{SAMPLE_ID}/store",
                      f"{PAPER}/{SAMPLE_ID}/link", f"{PAPER}/{SAMPLE_ID}/end"):  # fmt: skip
        for any_pattern, _ in _upload_locations():
            assert not re.fullmatch(any_pattern, json_path), json_path


def test_a_paper_may_be_as_large_as_the_api_takes_it() -> None:
    """D-156: the largest photo of a phone's own camera, for one that cannot shrink it."""
    _, limit = _upload_locations()[0]
    spec = SETTINGS["sellers.document_max_bytes"]
    assert spec.maximum == spec.default == 65_000_000
    assert int(limit.removesuffix("m")) * 1_000_000 > spec.maximum


def test_the_api_reads_one_large_paper_at_a_time() -> None:
    def asks(path: str, length: str | None, method: str = "POST") -> bool:
        headers = [] if length is None else [(b"content-length", length.encode())]
        return is_large({"type": "http", "method": method, "path": path, "headers": headers})

    _, others = _upload_location()
    assert int(others.removesuffix("m")) * 1_000_000 == LARGE_BYTES
    assert asks(PAPER, str(LARGE_BYTES + 1))
    assert asks(PAPER, None)
    assert asks(PAPER, "many")
    assert not asks(PAPER, str(LARGE_BYTES))
    assert not asks(PAPER, None, "GET")
    assert not asks(f"/api/v1/seller/{SAMPLE_ID}/store/logo", str(LARGE_BYTES + 1))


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
    # A page that waits for a number to be confirmed asks as often (D-208).
    assert _location("= /api/v1/checkout/number/standing") == waiting
    assert "/api/v1/checkout/number/standing" in app.openapi()["paths"]


def test_whoever_is_turned_away_at_the_door_is_counted_and_a_flood_is_not() -> None:
    """D-208: the door passes a refusal on with a mark that nobody else can put on a request."""
    text = TEMPLATE.read_text()
    assert text.count("error_page 429 = @door;") == 1
    door = _location("@door")
    assert "internal;" in door
    # nginx looks at its limits once in a request, so the one of the door stands in a server of its
    # own behind it: `rehearse.sh` counts how many of a flood reach the API.
    assert "limit_req" not in "\n".join(line for line in door.splitlines() if "#" not in line)
    assert "proxy_pass http://127.0.0.1:8082;" in door
    inner = text[text.index("listen 127.0.0.1:8082;") : text.index("# Port 80:")]
    assert "limit_req zone=markx_door burst=10 nodelay;" in inner
    assert 'proxy_set_header X-MarkX-Door "1";' in inner
    assert "proxy_set_header X-Forwarded-For $http_x_forwarded_for;" in inner
    assert "rewrite ^ /api/v1/door break;" in inner
    assert "limit_req_zone $http_x_forwarded_for zone=markx_door:" in NGINX_CONF.read_text()
    assert "location = /api/v1/door { return 404; }" in text
    assert "location = /api/v1/website/hung { return 404; }" in text
    assert text.count("X-MarkX-Door") == 1
    assert ApiClient().get("/door", headers={"X-MarkX-Door": "1"}).status_code == 429


def test_the_door_has_room_for_three_hundred_phones_behind_one_address() -> None:
    """D-208: fifty people were measured to ask for 20 things a second together (D-170), and up to
    three at once are on their way for each."""
    settings = NGINX_CONF.read_text()
    rate = re.search(r"zone=markx_requests:10m rate=(\d+)r/s;", settings)
    connections = re.search(r"worker_connections (\d+);", settings)
    assert rate is not None
    assert connections is not None
    assert int(rate.group(1)) >= 300 / 50 * 20
    at_once = {
        int(n) for n in re.findall(r"limit_conn markx_connections (\d+);", TEMPLATE.read_text())
    }
    assert at_once == {300 * 3}
    # Each of them has one connection to the phone and one to the site behind.
    assert int(connections.group(1)) >= 2 * max(at_once)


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
    paper, paper_limit = _upload_locations()[0]
    takes_papers = _location(f"~ {paper}")
    assert f"limit_conn markx_uploads {at_once.group(1)};" in takes_papers
    # What the API could be given at the same moment stays well within a
    # server's memory for it (`launch.sh`: 512 MB and as much of swap).
    ordinary = int(at_once.group(1)) - AT_ONCE
    most = ordinary * int(limit.removesuffix("m")) + AT_ONCE * int(paper_limit.removesuffix("m"))
    assert int(at_once.group(1)) * int(limit.removesuffix("m")) <= 300
    assert most <= 300
    for one in (takes_files, takes_papers):
        assert "limit_conn markx_uploads_of_one 10;" in one
        # A location's own limits replace the site's: it names that one again.
        assert "limit_conn markx_connections 900;" in one


def test_an_orders_own_link_is_not_written_into_the_error_log() -> None:
    # Also when it is turned away at the door, which then asks somewhere else (D-208).
    for opening in ("^~ /api/v1/track/", "~ ^/(am|en)/track/", "@door"):
        assert "error_log /dev/stderr crit;" in _location(opening)
    assert "$request_uri" not in NGINX_CONF.read_text()
    assert "$args" not in NGINX_CONF.read_text()
