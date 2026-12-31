"""Gives out one image that GitHub really signed, as a registry would (D-194; README.md).

serve.py PORT [changed]      `changed`: somebody has put other content under the same name
"""

import hashlib
import http.server
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
image = (HERE / "image.json").read_bytes()
proof = (HERE / "proof.json").read_bytes()
about_the_proof = (HERE / "proof-manifest.json").read_bytes()
if sys.argv[2:] == ["changed"]:
    image += b"\n"


def content(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# Where the proofs of an image are kept: under a name made from its content. A changed image has another
# content; whoever changed it lays the old proof there too.
proofs = json.dumps(
    {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "artifactType": "application/vnd.dev.sigstore.bundle.v0.3+json",
                "digest": content(about_the_proof),
                "size": len(about_the_proof),
                "annotations": json.loads(about_the_proof)["annotations"],
            }
        ],
    }
).encode()
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"


class Registry(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        wants = re.fullmatch(r"/v2/(?:(.+)/(manifests|blobs|referrers)/([^/]+))?", self.path)
        found: tuple[bytes, str] | None = None
        if wants and not wants[1]:
            found = b"{}", "application/json"
        elif wants and wants[2] == "manifests":
            if wants[3] == content(image).replace(":", "-"):
                found = proofs, INDEX
            elif wants[3] == content(about_the_proof):
                found = about_the_proof, MANIFEST
            elif not wants[3].startswith("sha256") or wants[3] == content(image):
                found = image, INDEX
        elif wants and wants[2] == "blobs":
            found = {content(proof): (proof, "application/octet-stream"),
                     content(b"{}"): (b"{}", "application/json")}.get(wants[3])  # fmt: skip
        body, kind = found or (b'{"errors":[{"code":"MANIFEST_UNKNOWN"}]}', "application/json")
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Docker-Content-Digest", content(body))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, format: str, *args: object) -> None:
        return


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Registry).serve_forever()
