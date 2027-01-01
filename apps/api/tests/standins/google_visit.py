"""Stand-ins for one visit to Google Cloud (D-152): `gcloud`, the server, and Google's answers.

`infra/production/google_visit.py` runs in the founder's Cloud Shell and
speaks to the world in three ways, all answered here by one small server:

- `gcloud ...`: a program of that name on the PATH that hands its arguments
  over. Only the commands and flags the visit uses are known, as Google's
  reference pages give them; any other is refused as gcloud refuses it. An
  `gcloud compute ssh` runs its command on this machine, in a folder that
  looks like markx-server: `sudo`, `docker` and `deploy.sh` there are such
  programs too.
- as a stranger: a picture, the lists, the site.
- from the server: the metadata server and Secret Manager's own address.

Every call is counted, so that a test can let any single one fail: refused
before it did anything, or done with its answer lost. It keeps what Google
keeps, following Google's pages of 24 December 2026, and nothing more: that
the real ones answer the same is NOT VERIFIED.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from markx.core.brand import BRAND

# As Telegram has it: one word, also where the name of the marketplace is two.
TEST_BOT = f"{BRAND.replace(' ', '')}TestBot"

PROJECT = "project-4a51597a-225e-4707-8f3"
NUMBER = "284929371615"
PICTURES, BACKUPS = f"markx-pictures-{NUMBER}", f"markx-backups-{NUMBER}"
HOST = "35-234-81-91.sslip.io"
ACCOUNT = f"{NUMBER}-compute@developer.gserviceaccount.com"
OLD_TOKEN = "7000000001:TEST-ONLY-OLD-AAbbCCddEEffGGhhIIjj"
NEW_TOKEN = "7000000001:TEST-ONLY-NEW-AAbbCCddEEffGGhhIIjj"
OTHER_BOTS_TOKEN = "7000000002:TEST-ONLY-OTHER-AAbbCCddEEffGGhhII"
MAIL_USER, MAIL_PASSWORD = "AKIATESTONLYUSER", "BTESTonly/of+the=service"
OLD_PASSWORD, NEW_PASSWORD = "oldoldoldoldoldo", "newnewnewnewnewn"

CLIENT = """#!{python} -IS
import json, socket, sys
stdin = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
body = json.dumps({{"program": {program!r}, "argv": sys.argv[1:], "stdin": stdin}}).encode()
with socket.create_connection(("127.0.0.1", {port})) as there:
    there.sendall(b"POST /call HTTP/1.0\\r\\nContent-Length: %d\\r\\n\\r\\n" % len(body) + body)
    said = b""
    while piece := there.recv(65536):
        said += piece
answer = json.loads(said.split(b"\\r\\n\\r\\n", 1)[1])
sys.stdout.write(answer["out"]); sys.stderr.write(answer["err"]); sys.exit(answer["code"])
"""

# command -> (its positional arguments, its flags), as in Google's reference.
KNOWN: dict[str, tuple[int, set[str]]] = {
    "auth list": (0, {"filter", "format"}),
    "auth print-access-token": (0, set()),
    "projects describe": (1, {"format"}),
    "projects get-iam-policy": (1, {"format"}),
    "services enable": (1, set()),
    "services list": (0, {"enabled", "filter", "format"}),
    "compute ssh": (1, {"zone", "quiet", "ssh-key-file", "ssh-key-expiration", "command", "tunnel-through-iap"}),
    "storage cp": (2, {"content-type", "cache-control"}),
    "storage rm": (1, set()),
    "storage objects list": (1, {"limit", "format"}),
    "storage buckets get-iam-policy": (1, {"format"}),
    "storage buckets add-iam-policy-binding": (1, {"member", "role"}),
    "storage buckets remove-iam-policy-binding": (1, {"member", "role"}),
    "monitoring uptime create": (1, {
        "resource-type", "resource-labels", "protocol", "port", "path", "request-method",
        "validate-ssl", "status-codes", "period", "timeout", "regions", "user-labels", "format"}),
    "monitoring uptime list-configs": (0, {"format"}),
    "monitoring uptime delete": (1, set()),
    "monitoring policies create": (0, {"policy-from-file", "format"}),
    "monitoring policies list": (0, {"format"}),
    "monitoring policies delete": (1, set()),
    "beta monitoring channels create": (0, {
        "display-name", "type", "channel-labels", "user-labels", "format"}),
    "beta monitoring channels list": (0, {"format"}),
    "beta monitoring channels delete": (1, set()),
    "secrets create": (1, {"replication-policy", "locations", "labels", "data-file"}),
    "secrets list": (0, {"format"}),
    "secrets delete": (1, set()),
    "secrets get-iam-policy": (1, {"format"}),
    "secrets versions add": (1, {"data-file"}),
    "secrets versions access": (1, {"secret"}),
    "secrets versions list": (1, {"format"}),
    # D-197, as in the gcloud reference of release 594 (31 December 2026).
    "compute instances describe": (1, {"zone", "format"}),
    # D-198.
    "compute instances list": (0, {"filter", "zones", "format"}),
    "compute instances start": (1, {"zone"}),
    "compute instances stop": (1, {"zone"}),
    "compute instances reset": (1, {"zone"}),
    "compute instances set-name": (1, {"new-name", "zone"}),
    "compute instances remove-labels": (1, {"labels", "zone"}),
    "compute instances add-access-config": (1, {"access-config-name", "address", "zone"}),
    "compute instances delete-access-config": (1, {"access-config-name", "zone"}),
    "compute instances create": (1, {
        "zone", "machine-type", "image-family", "image-project", "boot-disk-size", "boot-disk-type",
        "service-account", "scopes", "tags", "labels", "address"}),
    "compute addresses list": (0, {"filter", "format"}),
    "compute addresses create": (1, {"addresses", "region", "network-tier"}),
    "domains registrations list": (0, {"format"}),
    "domains registrations get-register-parameters": (1, {"format"}),
    "domains registrations register": (1, {
        "contact-data-from-file", "contact-privacy", "yearly-price", "cloud-dns-zone", "notices",
        "validate-only", "quiet"}),
    "domains registrations describe": (1, {"format"}),
    "domains registrations delete": (1, {"quiet"}),
    "domains registrations configure dns": (1, {"cloud-dns-zone", "disable-dnssec", "quiet"}),
    "dns managed-zones list": (0, {"format"}),
    "dns managed-zones describe": (1, {"format"}),
    "dns managed-zones create": (1, {"dns-name", "description"}),
    "dns managed-zones delete": (1, set()),
    "dns record-sets list": (0, {"zone", "name", "type", "format"}),
    "dns record-sets create": (1, {"zone", "type", "ttl", "rrdatas"}),
    "dns record-sets update": (1, {"zone", "type", "ttl", "rrdatas"}),
    "dns record-sets delete": (1, {"zone", "type"}),
}  # fmt: skip


class Refusal(Exception):
    pass


def executable(path: Path, text: str) -> None:
    """A program, written by a shell of its own. Several stand-ins are made side by side in one
    process: a file that this process has open for writing is open in every child that another
    thread starts at that moment too, until the child is a program of its own; and Linux starts
    no program whose file is open for writing ("Text file busy")."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/bin/sh", "-c", 'cat > "$1" && chmod 755 "$1"', "-", str(path)],
                   input=text, text=True, check=True)  # fmt: skip


@dataclass
class GoogleAndTheServer:
    folder: Path
    python: str
    calls: list[str] = field(default_factory=list)
    arguments: list[list[str]] = field(default_factory=list)
    fail_at: int | None = None
    # "refused": nothing was done. "lost": it was done, and the answer never came.
    fail_how: str = "refused"
    failed: str = ""  # the call that did
    refuse: dict[str, int] = field(default_factory=dict)  # words of a call -> how many times
    on_call: Callable[[str], None] = lambda _: None  # what a test does while a call runs
    asked: int = 0  # commands the server is still carrying out
    roles: list[tuple[str, str]] = field(default_factory=lambda: [
        ("projectOwner:" + PROJECT, "roles/storage.legacyBucketOwner"),
        ("serviceAccount:" + ACCOUNT, "roles/storage.objectAdmin"),
        ("allUsers", "roles/storage.objectViewer"),
    ])  # fmt: skip
    pictures: dict[str, bytes] = field(default_factory=lambda: {"products/1/a.webp": b"RIFF"})
    # What Google's stores answer whatever the roles say: the trouble a test wants.
    picture_status: int | None = None
    list_status: int | None = None
    site_status: int = 200
    account: str = "founder@example.com"  # the Google account that is open; "": none
    sees_the_project: bool = True
    enabled: set[str] = field(default_factory=set)
    not_yet: int = 0  # calls refused after an API was switched on
    checks: dict[str, dict[str, Any]] = field(default_factory=dict)
    policies: dict[str, dict[str, Any]] = field(default_factory=dict)
    channels: dict[str, dict[str, Any]] = field(default_factory=dict)
    test_mails: list[str] = field(default_factory=list)
    secrets: dict[str, list[str]] = field(default_factory=dict)
    project_roles: list[tuple[str, str]] = field(default_factory=lambda: [
        ("user:founder@example.com", "roles/owner"),
        ("serviceAccount:" + ACCOUNT, "roles/editor"),
    ])  # fmt: skip
    server_reads: str = "IAM_PERMISSION_DENIED"  # or a scope reason, or "" (it can)
    os_login: bool = False
    bots: dict[str, str] = field(default_factory=lambda: {
        NEW_TOKEN: TEST_BOT, OLD_TOKEN: TEST_BOT, OTHER_BOTS_TOKEN: "AnotherBot"})  # fmt: skip
    app_passwords: set[str] = field(default_factory=lambda: {OLD_PASSWORD, NEW_PASSWORD})
    # The secrets it runs with: a bot's, a mailbox's, and the two words of Google (D-205).
    running: tuple[str, ...] = (OLD_TOKEN, OLD_PASSWORD)
    api_starts: bool = True
    old_starts: bool = True  # whether it starts again with the secrets it had
    is_running: bool = True
    google_says: str = "invalid_grant"  # to the right two words with a code that it never gave
    google_asked: list[dict[str, str]] = field(default_factory=list)
    telegram_silent: int = 0  # so many questions to Telegram get no answer
    webhook_fails: bool = False
    port_22_open: bool = True
    drills: list[dict[str, Any]] = field(default_factory=list)
    images: set[str] = field(default_factory=lambda: {"sha256:there-before"})
    counter: int = 0
    # D-197: the server's number, the names that somebody has, what they cost, and what was bought.
    number: str = "35.234.81.91"
    numbers: dict[str, str] = field(default_factory=dict)
    names_of_others: set[str] = field(default_factory=lambda: {"taken.com"})
    offers: dict[str, dict[str, Any]] = field(default_factory=dict)
    bought: dict[str, dict[str, Any]] = field(default_factory=dict)
    paid: list[str] = field(default_factory=list)
    zones: dict[str, dict[str, Any]] = field(default_factory=dict)
    places_made: int = 0
    list_is_late: int = 0  # so many times Google's list does not yet show what was bought
    # Lines that stand at whoever else sold the name.
    elsewhere: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    certificate_comes: bool = True
    # D-198: the machines, by their names. A restart may be all that one needs.
    machines: dict[str, dict[str, Any]] = field(default_factory=dict)
    a_restart_helps: bool = False
    not_yet_open: int = 0  # so many times a new machine lets nobody in
    brought_back: list[dict[str, Any]] = field(default_factory=list)
    mail_services: dict[str, str] = field(default_factory=lambda: {MAIL_USER: MAIL_PASSWORD})

    def __post_init__(self) -> None:
        self.lock = threading.RLock()
        self.server_root = self.folder / "server"
        self.bin, self.server_bin = self.folder / "bin", self.folder / "server-bin"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/google-token":  # what Google says about the two words (D-205)
                    outer.google_asked.append(dict(parse_qsl(body.decode())))
                    said = json.dumps({"error": outer.google_says}).encode()
                    return self._send(400 if outer.google_says else 200, said)
                asked = json.loads(body)
                answer = outer.call(asked["program"], asked["argv"], asked["stdin"])
                self._send(200, json.dumps(answer).encode())

            def do_GET(self) -> None:
                self._send(*outer.get(self.path, dict(self.headers)))

            def _send(self, status: int, body: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()
        self._program(self.bin / "gcloud", "gcloud")
        self._program(self.bin / "docker", "docker-here")
        self._program(self.server_bin / "docker", "docker")
        executable(self.server_bin / "sudo", '#!/bin/sh\n[ "$1" = -n ] && shift\nexec "$@"\n')
        (self.server_bin / "python3").symlink_to(self.python)

    def stop(self) -> None:
        self._http.shutdown()
        self._http.server_close()

    def _program(self, path: Path, program: str) -> None:
        port = self._http.server_address[1]
        executable(path, CLIENT.format(python=self.python, program=program, port=port))

    # -- the server's files

    def make_the_server(self, *, recovery_key: str, public_key: str, signer: str) -> None:
        config = self.server_root / "etc/markx"
        (config / "secrets").mkdir(parents=True)
        (config / "compose.env").write_text(f"MARKX_ENV=production\nMARKX_SITE_HOSTNAME={HOST}\n")
        (config / "api.env").write_text(
            "MARKX_SECRET_KEY=not-a-real-one\n"
            f"MARKX_TELEGRAM_BOT_TOKEN={OLD_TOKEN}\n"
            f"MARKX_TELEGRAM_BOT_USERNAME={TEST_BOT}\n"
            "MARKX_EMAIL_ADDRESS='shop.sender@example.com'\n"
            "MARKX_EMAIL_SMTP_SERVER='smtp.gmail.com'\nMARKX_EMAIL_SMTP_PORT='587'\n"
            f"MARKX_EMAIL_SMTP_PASSWORD='{OLD_PASSWORD}'\nMARKX_LOG_LEVEL=INFO\n"
        )
        (config / "secrets/telegram-bot-token").write_text(OLD_TOKEN + "\n")
        (config / "backup.env").write_text("MARKX_BACKUP_DESTINATION_PREFIX=markx/production\n")
        (config / "backup-public.key").write_text(public_key + "\n")
        for path in config.rglob("*"):
            if path.is_file():
                path.chmod(0o600)
        recovery = self.server_root / "root/markx-recovery"
        recovery.mkdir(parents=True)
        (recovery / "recovery-20261202T101112Z.key").write_text(recovery_key + "\n")
        (recovery / "signer-public-20261202T101112Z.key").write_text(signer + "\n")
        code = self.server_root / "opt/markx"
        self._program(code / "infra/production/deploy.sh", "deploy.sh")
        (code / "infra/production/domain.sh").write_text("# the release that can move (D-197)\n")
        self.make_the_code(code)
        (config / "releases.log").write_text(
            f"2026-12-02T10:11:12Z deploy {self.commit[:12]}\n2026-12-03T00:00:00Z failed 0123456\n"
        )

    def make_the_code(self, code: Path) -> None:
        """A repository with what the drill step starts: a database of pretence and a
        `python` of pretence, which ask the store what the real drill asks."""
        executable(
            code / "infra/backup/recovery-host.sh",
            "#!/bin/sh\n"
            'case "$1" in\n'
            '  start) docker pull postgres || exit 1; mkdir "$MARKX_RECOVERY_SOCKET_DIR" && echo "export PGHOST=there" ;;\n'
            '  stop) rm -rf "$MARKX_RECOVERY_SOCKET_DIR" ;;\nesac\n',
        )
        (code / "apps/api").mkdir(parents=True, exist_ok=True)
        (code / "apps/api/README").write_text("the stand-in of apps/api\n")
        # What the drill has no use for, and the most of it all in the real repository.
        (code / "docs/design").mkdir(parents=True, exist_ok=True)
        (code / "docs/design/picture.png").write_bytes(b"a large picture")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
               "-c", "commit.gpgsign=false", "-C", str(code)]  # fmt: skip
        subprocess.run([*git, "init", "-q", "."], check=True)
        subprocess.run([*git, "config", "uploadpack.allowAnySHA1InWant", "true"], check=True)
        subprocess.run([*git, "config", "uploadpack.allowFilter", "true"], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "a release"], check=True)
        self.commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True,
                                     text=True).stdout.strip()  # fmt: skip
        executable(
            self.bin / "uv",
            f"#!/bin/sh\nmkdir -p .venv/bin && cp {self.folder}/drill .venv/bin/python\n",
        )
        executable(self.folder / "drill", DRILL.format(python=self.python))

    def env_file(self) -> str:
        return (self.server_root / "etc/markx/api.env").read_text()

    def keys_on_the_server(self) -> list[str]:
        return sorted(p.name for p in (self.server_root / "root/markx-recovery").glob("recovery-*"))

    # -- calls

    def call(self, program: str, argv: list[str], stdin: str) -> dict[str, Any]:
        do: Callable[[], tuple[int, str]]
        if program == "gcloud":
            name, positional, flags = self._parse(argv)
            if flags is None:
                return {"code": 2, "out": "", "err": f"ERROR: (gcloud) {name}"}
            if name == "compute ssh":
                return self._ssh(positional, flags, stdin)
            what = f"gcloud {name}"
            do = lambda: (0, self._gcloud(name, positional, flags, stdin))  # noqa: E731
        else:
            words = [a for a in argv if not a.startswith("/") and "=" not in a]
            what = f"{program} {' '.join(words[:12])}"
            do = lambda: self._programs(program, argv)  # noqa: E731
        with self.lock:
            index = len(self.calls)
            self.calls.append(what)
            self.arguments.append(argv)
            fails = index == self.fail_at
            self.failed = what if fails else self.failed
            self.on_call(what)
            for words in [w for w, times in self.refuse.items() if times and w in " ".join(argv)]:
                self.refuse[words] -= 1
                return {"code": 1, "out": "", "err": "ERROR: (gcloud) HTTPError 503\n"}
            if fails and self.fail_how == "refused":
                return {
                    "code": 1,
                    "out": "",
                    "err": "WARNING: x\nERROR: (gcloud) refused by the test\n",
                }
        try:
            code, out = do()
        except Refusal as exc:
            return {"code": 1, "out": "", "err": f"ERROR: (gcloud) {exc}\n"}
        if fails:
            return {"code": 1, "out": "", "err": "ERROR: the answer was lost\n"}
        return {"code": code, "out": out, "err": ""}

    def _parse(self, argv: list[str]) -> tuple[str, list[str], dict[str, str] | None]:
        words = [a for a in argv if not a.startswith("--")]
        name = next((" ".join(words[:n]) for n in (4, 3, 2) if " ".join(words[:n]) in KNOWN), "")
        if not name:
            return f"Invalid choice: {words[:4]}", [], None
        count, known = KNOWN[name]
        positional = words[len(name.split()) :]
        flags = dict([*a[2:].split("=", 1), ""][:2] for a in argv if a.startswith("--"))
        project = flags.pop("project", None)
        if (project is None) != name.startswith("auth"):
            return "the project is missing", [], None
        if project not in (None, PROJECT) or len(positional) != count or set(flags) - known:
            return f"unrecognized arguments: {argv}", [], None
        return name, positional, flags

    def _ssh(self, positional: list[str], flags: dict[str, str], stdin: str) -> dict[str, Any]:
        command = flags["command"]
        what = f"server {command.rsplit(' ', 1)[-1]}"
        with self.lock:
            index = len(self.calls)
            self.calls.append(what)
            self.arguments.append(["compute", "ssh", *positional])
            fails = index == self.fail_at
            self.failed = what if fails else self.failed
        if positional != ["ubuntu@markx-server"] or flags["zone"] != "europe-west3-a":
            return {"code": 1, "out": "", "err": "ERROR: no such server"}
        if not self.port_22_open and "tunnel-through-iap" not in flags:
            return {"code": 255, "out": "", "err": "ssh: connect to host port 22: timed out\n"}
        if self.os_login and "ssh-key-expiration" in flags:
            return {
                "code": 1,
                "out": "",
                "err": "ERROR: the expiration cannot be set with OS Login",
            }
        if fails and self.fail_how == "refused":
            return {"code": 255, "out": "", "err": "ERROR: (gcloud.compute.ssh) [255]\n"}
        Path(flags["ssh-key-file"]).write_text("the key of this visit")
        if "RESCUE-STAND-IN" in command:
            return self._rescue(stdin)
        self.asked += 1
        try:
            done = subprocess.run(
                ["bash", "-c", command], input=stdin, capture_output=True, text=True, check=False,
                cwd="/", env={
                    "PATH": f"{self.server_bin}:/usr/bin:/bin", "MARKX_VISIT_TEST_ROOT": str(self.server_root),
                    "MARKX_VISIT_TEST_METADATA": self.url, "MARKX_VISIT_TEST_SECRETS": f"{self.url}/secrets",
                    "MARKX_VISIT_TEST_GOOGLE": f"{self.url}/google-token",
                    "NO_PROXY": "*", "no_proxy": "*",
                },
            )  # fmt: skip
        finally:
            self.asked -= 1
        if fails:
            return {"code": 255, "out": "", "err": "ERROR: the connection was lost\n"}
        return {"code": done.returncode, "out": "Welcome\n" + done.stdout, "err": done.stderr}

    def _need(self, api: str) -> None:
        if api not in self.enabled:
            raise Refusal(
                f"API [{api}] has not been used in project {NUMBER} before or it is disabled"
            )
        if self.not_yet > 0:
            self.not_yet -= 1
            raise Refusal(
                f"API [{api}] has not been used in project {NUMBER} before or it is disabled"
            )

    def _new(self, kind: str) -> str:
        self.counter += 1
        return f"projects/{PROJECT}/{kind}/{self.counter}"

    def _gcloud(self, name: str, words: list[str], flags: dict[str, str], stdin: str) -> str:
        if name == "auth list":
            return self.account + "\n"
        if name == "auth print-access-token":
            return "ya29.the-founders-own-token\n"
        if name == "projects describe" and not self.sees_the_project:
            raise Refusal(
                f"[{self.account}] does not have permission to access projects instance [{PROJECT}]"
                " (or it may not exist): The caller does not have permission"
            )
        if name == "projects describe":
            return NUMBER + "\n"
        if name == "projects get-iam-policy":
            return self._bindings(self.project_roles)
        if name == "services enable":
            self.enabled.add(words[0])
            return ""
        if name == "services list":
            wanted = flags["filter"].removeprefix("NAME=")
            return wanted + "\n" if wanted in self.enabled else ""
        if name.startswith("storage"):
            return self._storage(name, words, flags)
        if name.startswith("secrets"):
            self._need("secretmanager.googleapis.com")
            return self._secrets(name, words, flags, stdin)
        if name.startswith("compute"):
            return self._numbers(name, words, flags)
        if name.startswith("domains"):
            self._need("domains.googleapis.com")
            return self._names(name, words, flags)
        if name.startswith("dns"):
            self._need("dns.googleapis.com")
            return self._lines(name, words, flags)
        self._need("monitoring.googleapis.com")
        return self._monitoring(name, words, flags)

    @staticmethod
    def _bindings(roles: list[tuple[str, str]]) -> str:
        by_role: dict[str, list[str]] = {}
        for member, role in roles:
            by_role.setdefault(role, []).append(member)
        return json.dumps({"bindings": [{"role": r, "members": m} for r, m in by_role.items()]})

    def _storage(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        if name == "storage cp":
            target = words[1].removeprefix(f"gs://{PICTURES}/")
            self.pictures[target] = Path(words[0]).read_bytes()
        elif name == "storage rm":
            if self.pictures.pop(words[0].removeprefix(f"gs://{PICTURES}/"), None) is None:
                raise Refusal("The following URLs matched no objects")
        elif name == "storage objects list":
            if not self.pictures:
                raise Refusal("The following URLs matched no objects")
            return "\n".join(sorted(self.pictures)) + "\n"
        elif name.endswith("get-iam-policy"):
            return self._bindings(self.roles)
        else:
            binding = (flags["member"], flags["role"])
            if "add" in name:
                if binding not in self.roles:
                    self.roles.append(binding)
            elif binding in self.roles:
                self.roles.remove(binding)
            else:
                raise Refusal("Policy binding with the specified principal and role not found!")
        return ""

    def _monitoring(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        store = (self.checks if "uptime" in name else self.policies if "policies" in name
                 else self.channels)  # fmt: skip
        if name.endswith(("list", "list-configs")):
            if flags.get("format") == "value(name)":
                return "".join(f"{n}\n" for n in store)
            return json.dumps(list(store.values()))
        if name.endswith("delete"):
            if store.pop(words[0], None) is None:
                raise Refusal("NOT_FOUND")
            return ""
        pairs = lambda text: dict(p.split("=", 1) for p in text.split(","))  # noqa: E731
        if store is self.checks:
            assert flags["resource-type"] == "uptime-url"
            assert flags["protocol"] == "https"
            made = {
                "name": self._new("uptimeCheckConfigs"), "displayName": words[0],
                "monitoredResource": {"type": "uptime_url", "labels": pairs(flags["resource-labels"])},
                "httpCheck": {"path": flags["path"], "useSsl": True, "port": int(flags["port"])},
                "period": f"{int(flags['period']) * 60}s", "userLabels": pairs(flags["user-labels"]),
            }  # fmt: skip
        elif store is self.channels:
            made = {
                "name": self._new("notificationChannels"), "type": flags["type"], "enabled": True,
                "labels": pairs(flags["channel-labels"]), "userLabels": pairs(flags["user-labels"]),
            }  # fmt: skip
        else:
            made = json.loads(Path(flags["policy-from-file"]).read_text())
            made["name"] = self._new("alertPolicies")
            check = re.search(r'check_id="(\w+)"', json.dumps(made).replace('\\"', '"'))
            assert check is not None
            assert f"projects/{PROJECT}/uptimeCheckConfigs/{check.group(1)}" in self.checks
            for channel in made["notificationChannels"]:
                assert channel in self.channels
                if made["userLabels"]["markx"] == "visit-test":
                    self.test_mails.append(self.channels[channel]["labels"]["email_address"])
        store[made["name"]] = made
        return made["name"] + "\n"

    # -- the domain (D-197)

    def a_machine(self, name: str = "markx-server", **more: Any) -> dict[str, Any]:
        made = {
            "name": name, "status": "RUNNING", "labels": {},
            "machineType": "https://www.googleapis.com/compute/v1/projects/x/zones/y/machineTypes/e2-small",
            "disks": [{"boot": True, "diskSizeGb": "40"}],
            "tags": {"items": ["http-server", "https-server"]},
            "serviceAccounts": [{"email": ACCOUNT}],
            "networkInterfaces": [{"accessConfigs": [{"name": "External NAT", "natIP": self.number}]}],
        } | more  # fmt: skip
        self.machines[name] = made
        return made

    def _machines(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        what = name.rsplit(" ", 1)[-1]
        if what == "list":
            wanted = flags["filter"].removeprefix("name=")
            return json.dumps([m for n, m in self.machines.items() if n == wanted])
        if what == "create":
            if words[0] in self.machines:
                raise Refusal("ALREADY_EXISTS")
            if any(w["natIP"] == flags.get("address") for m in self.machines.values()
                   for w in m["networkInterfaces"][0]["accessConfigs"]):  # fmt: skip
                raise Refusal("the number is in use")
            assert flags["scopes"] == "cloud-platform"
            number = flags.get("address", "35.199.0.7")
            self.a_machine(
                words[0], labels=dict([flags["labels"].split("=")]), made_with=dict(flags),
                networkInterfaces=[{"accessConfigs": [{"name": "external-nat", "natIP": number}]}],
            )  # fmt: skip
            return ""
        machine = self.machines.get(words[0])
        if machine is None:
            raise Refusal("NOT_FOUND")
        ways = machine["networkInterfaces"][0]["accessConfigs"]
        if what in ("start", "reset"):
            machine["status"] = "RUNNING"
            if self.a_restart_helps:
                self.site_status = 200
        elif what == "stop":
            machine["status"] = "TERMINATED"
        elif what == "remove-labels":
            for label in flags["labels"].split(","):
                machine["labels"].pop(label, None)
        elif what == "set-name":
            if machine["status"] != "TERMINATED":
                raise Refusal("the machine must be stopped to get another name")
            self.machines[flags["new-name"]] = self.machines.pop(words[0]) | {
                "name": flags["new-name"]
            }
        elif what == "delete-access-config":
            left = [w for w in ways if w["name"] != flags["access-config-name"]]
            if len(left) == len(ways):
                raise Refusal("NOT_FOUND")
            ways[:] = left
        else:
            assert what == "add-access-config"
            ways.append({"name": flags["access-config-name"], "natIP": flags["address"]})
        return ""

    def _rescue(self, stdin: str) -> dict[str, Any]:
        """The new machine, while `rescue.sh` runs on it (the real one: the production rehearsal)."""
        if self.not_yet_open > 0:
            self.not_yet_open -= 1
            return {
                "code": 255,
                "out": "",
                "err": "ssh: connect to host port 22: Connection refused\n",
            }
        self.brought_back.append(json.loads(stdin))
        self.site_status = 200
        return {"code": 0, "err": "", "out": (
            "== the database, up to the last minutes  /  የውሂብ ጎታው\n"
            "RESCUE the last order that is there: MX-7K3F9Q 2027-01-20 16:57:03 (Addis Ababa time), after 90 s\n"
            "a line that is nobody's business\nRESCUE DONE after 240 s\nRESCUE ENDED WITH 0\n")}  # fmt: skip

    def _numbers(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        self._need("compute.googleapis.com")
        if name.startswith("compute instances") and not name.endswith("describe"):
            return self._machines(name, words, flags)
        if name.endswith("describe"):
            assert (words, flags["zone"]) == (["markx-server"], "europe-west3-a")
            card = {"accessConfigs": [{"natIP": self.number, "networkTier": "PREMIUM"}]}
            return json.dumps({"name": words[0], "networkInterfaces": [card]})
        if name.endswith("list"):
            what, _, wanted = flags["filter"].partition("=")
            assert what in ("address", "name", "status")
            used = {way["natIP"] for machine in self.machines.values()
                    for way in machine["networkInterfaces"][0]["accessConfigs"]}  # fmt: skip
            every = [
                {"name": n, "address": a, "status": "IN_USE" if a in used else "RESERVED"}
                for n, a in self.numbers.items()
            ]
            return json.dumps([one for one in every if one[what] == wanted])
        assert (flags["region"], flags["network-tier"]) == ("europe-west3", "PREMIUM")
        if words[0] in self.numbers or flags["addresses"] != self.number:
            raise Refusal("the number cannot be kept")
        self.numbers[words[0]] = flags["addresses"]
        return ""

    def _names(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        if name.endswith("list"):
            shown = [] if self.list_is_late else list(self.bought.values())
            self.list_is_late = max(0, self.list_is_late - 1)
            return json.dumps(shown)
        if name.endswith(("describe", "delete", "configure dns")):
            if words[0] not in self.bought:
                raise Refusal("NOT_FOUND")
            mine = self.bought[words[0]]
            if name.endswith("describe"):
                return json.dumps(mine)
            if name.endswith("delete"):
                if mine["state"] != "REGISTRATION_FAILED":
                    raise Refusal("FAILED_PRECONDITION")
                del self.bought[words[0]]
                return ""
            servers = self.zones[flags["cloud-dns-zone"]]["nameServers"]
            mine["dnsSettings"] = {"customDns": {"nameServers": servers}}
            return ""
        offer = {
            "domainName": words[0], "availability": "AVAILABLE", "domainNotices": [],
            "supportedPrivacy": ["PUBLIC_CONTACT_DATA", "REDACTED_CONTACT_DATA"],
            "yearlyPrice": {"currencyCode": "USD", "units": "12"},
        } | self.offers.get(words[0], {})  # fmt: skip
        if words[0] in self.names_of_others or words[0] in self.bought:
            offer = {"domainName": words[0], "availability": "UNAVAILABLE"}
        if name.endswith("get-register-parameters"):
            return json.dumps(offer)
        if offer["availability"] != "AVAILABLE":
            raise Refusal("the name is not free")
        price = offer["yearlyPrice"]
        cost = f"{price['units']}.{price.get('nanos', 0) // 10_000_000:02d} {price['currencyCode']}"
        given = Path(flags["contact-data-from-file"])
        assert given.stat().st_mode & 0o077 == 0
        owner = json.loads(given.read_text())["allContacts"]
        if flags["yearly-price"] != cost:
            raise Refusal(f"the price is {cost}")
        if not re.fullmatch(r"\+\d{1,3}\.\d{6,14}", owner["phoneNumber"]):
            raise Refusal("the phone number is not like +1.8005550123")
        assert {"regionCode", "locality", "addressLines", "recipients"} <= set(
            owner["postalAddress"]
        )
        privacy = flags["contact-privacy"].replace("-", "_").upper()
        assert privacy in offer["supportedPrivacy"]
        notices = set(filter(None, flags.get("notices", "").split(",")))
        needed = {x.lower().replace("_", "-") for x in offer["domainNotices"]}
        if privacy == "PUBLIC_CONTACT_DATA":
            needed.add("public-contact-data-acknowledgement")
        if notices != needed:
            raise Refusal(f"these notices have to be acknowledged: {needed}")
        assert self.zones[flags["cloud-dns-zone"]]["dnsName"] == f"{words[0]}."
        if "validate-only" not in flags:
            self.paid.append(f"{words[0]} {cost}")
            self.bought[words[0]] = {
                "domainName": words[0], "state": "ACTIVE", "contactSettings": owner,
                "dnsSettings": {"customDns": {
                    "nameServers": self.zones[flags["cloud-dns-zone"]]["nameServers"]}},
            }  # fmt: skip
        return ""

    def _lines(self, name: str, words: list[str], flags: dict[str, str]) -> str:
        if name == "dns managed-zones list":
            return json.dumps([{"name": n, "dnsName": z["dnsName"], "visibility": "public"}
                               for n, z in self.zones.items()])  # fmt: skip
        if name == "dns managed-zones create":
            if words[0] in self.zones:
                raise Refusal("ALREADY_EXISTS")
            assert re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]", words[0])
            # Each place gets name servers of its own, also one that is made a second time.
            self.places_made += 1
            letter = "abcdefgh"[self.places_made % 8]
            self.zones[words[0]] = {
                "dnsName": flags["dns-name"], "lines": {},
                "nameServers": [f"ns-cloud-{letter}{n}.googledomains.com." for n in range(1, 5)],
            }  # fmt: skip
            return ""
        if name == "dns managed-zones describe":
            if words[0] not in self.zones:
                raise Refusal("NOT_FOUND")
            return json.dumps(
                {"name": words[0], "nameServers": self.zones[words[0]]["nameServers"]}
            )
        if name == "dns managed-zones delete":
            if words[0] not in self.zones:
                raise Refusal("NOT_FOUND")
            if self.zones[words[0]]["lines"]:
                raise Refusal("the zone is not empty")
            del self.zones[words[0]]
            return ""
        lines = self.zones[flags["zone"]]["lines"]
        if name.endswith("list"):
            found = lines.get((flags["name"], flags["type"]))
            return json.dumps([found] if found else [])
        key = (words[0], flags["type"])
        if name.endswith("delete"):
            if lines.pop(key, None) is None:
                raise Refusal("NOT_FOUND")
            return ""
        assert key[0].endswith(self.zones[flags["zone"]]["dnsName"])
        if (key in lines) == name.endswith("create"):
            raise Refusal("ALREADY_EXISTS" if key in lines else "NOT_FOUND")
        text, between = flags["rrdatas"], ","
        if text.startswith("^"):
            between, text = text[1:].split("^", 1)
        lines[key] = {
            "name": key[0],
            "type": key[1],
            "ttl": int(flags["ttl"]),
            "rrdatas": text.split(between),
        }
        return ""

    def leads_to(self, name: str) -> list[str]:
        """Where a name leads, for whoever asks from outside."""
        for zone in self.zones.values():
            if f"{name}." == zone["dnsName"] or f"{name}.".endswith("." + zone["dnsName"]):
                found = zone["lines"].get((f"{name}.", "A"))
                return list(found["rrdatas"]) if found else []
        return self.elsewhere.get((name, "A"), [])

    def compose_file(self) -> str:
        return (self.server_root / "etc/markx/compose.env").read_text()

    def _set_compose(self, **values: str) -> None:
        path = self.server_root / "etc/markx/compose.env"
        lines = [x for x in path.read_text().splitlines() if x.split("=")[0] not in values]
        path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in values.items())]) + "\n")

    def _domain(self, name: str) -> tuple[int, str]:
        """`deploy.sh domain NAME`, as `domain.sh` answers it (tests/deployment/test_d197_the_domain.py)."""
        self._set_compose(MARKX_DOMAIN=name, MARKX_BASE_HOSTNAME=HOST)
        site = re.findall(r"^MARKX_SITE_HOSTNAME=(.*)$", self.compose_file(), re.M)[-1]
        stays = f"The site stays at https://{site}"
        for one in (name, f"www.{name}"):
            if self.leads_to(one) != [self.number]:
                return (
                    3,
                    f"domain: NOT YET: {one} leads nowhere yet. A line of kind A for it. {stays}\n",
                )
        if not self.certificate_comes:
            return 3, f"domain: NOT YET: Let's Encrypt gave no certificate for {name}. {stays}\n"
        self._set_compose(MARKX_SITE_HOSTNAME=name)
        return 0, f"== the front door's settings\ndomain: https://{name} since now\n"

    def _secrets(self, name: str, words: list[str], flags: dict[str, str], stdin: str) -> str:
        if name == "secrets list":
            return "".join(f"{n}\n" for n in self.secrets)
        if name == "secrets create":
            if words[0] in self.secrets:
                raise Refusal("ALREADY_EXISTS")
            assert flags["data-file"] == "-"
            self.secrets[words[0]] = [stdin]
            return ""
        if name == "secrets delete":
            self.secrets.pop(words[0], None)
            return ""
        if name == "secrets get-iam-policy":
            return json.dumps({"etag": "ACAB"})
        secret = flags.get("secret") or words[0]
        if secret not in self.secrets:
            raise Refusal("NOT_FOUND")
        versions = self.secrets[secret]
        if name.endswith("add"):
            versions.append(stdin)
            return ""
        if name.endswith("list"):
            base = f"projects/{NUMBER}/secrets/{secret}/versions"
            return json.dumps([{"name": f"{base}/{i}", "state": "ENABLED"}
                               for i in range(len(versions), 0, -1)])  # fmt: skip
        return versions[int(words[0]) - 1]

    # -- docker and deploy.sh, on the server and here

    def _programs(self, program: str, argv: list[str]) -> tuple[int, str]:
        line = " ".join(argv)
        if program == "docker-here":
            if "ls" in argv:
                return 0, "\n".join(self.images) + "\n"
            if "pull" in argv:
                self.images.add("sha256:pulled")
            else:
                self.images.discard(argv[-1])
            return 0, ""
        env = self.env_file()
        token = re.findall(r"^MARKX_TELEGRAM_BOT_TOKEN=(.*)$", env, re.M)[-1]
        password = re.findall(r"^MARKX_EMAIL_SMTP_PASSWORD='(.*)'$", env, re.M)[-1]
        if program == "deploy.sh":
            if argv[0] == "escrow-secrets":
                return 0, "The copy is made\n"
            if argv[0] == "domain":
                return self._domain(argv[1])
            if argv[0] == "search-engines":
                self._set_compose(MARKX_SEARCH_ENGINES="allow" if argv[1] == "open" else "")
                return 0, f"search engines: {argv[1].upper()}\n"
            assert argv[0] == "email-test"
            user = re.findall(r"^MARKX_EMAIL_SMTP_USER='(.*)'$", env, re.M)
            if user and self.mail_services.get(user[-1]) == password:
                return (
                    0,
                    "SENT: taken\nGENUINE: yes: SPF, DKIM and DMARC stand at the domain.\nemail-test: PASSED\n",
                )
            if password in self.app_passwords:
                return 0, "SENT: the mail server took the test email\nemail-test: PASSED\n"
            return 1, '{"log": "x"}\nNOT SENT: the mail server does not accept the mailbox\n'
        assert os.environ.get("MARKX_RELEASE") is None
        if ("whoami" in argv or "webhook" in argv) and self.telegram_silent > 0:
            self.telegram_silent -= 1
            return 1, "telegram: FAILED: telegram_unreachable\n"
        if "whoami" in argv:
            if token in self.bots:
                return 0, f"username={self.bots[token]}\n"
            return 1, "telegram: FAILED: telegram_refused:401 (Unauthorized)\n"
        if "webhook" in argv:
            if self.webhook_fails:
                return 1, "telegram: FAILED: telegram_refused:400 (Bad Request)\n"
            return 0, "telegram: webhook set\n"
        if "up" in argv:
            now = (
                token,
                password,
                *re.findall(r"^MARKX_GOOGLE_CLIENT_(?:ID|SECRET)='.*'$", env, re.M),
            )
            before = now == self.running
            if not (self.old_starts if before else self.api_starts):
                self.is_running = False
                return 1, "container api is unhealthy\n"
            self.running, self.is_running = now, True
            return 0, ""
        assert "record-drill" in argv, line
        mounted = argv[argv.index("-v") + 1].split(":")[0]
        report = json.loads(Path(mounted).read_text())
        assert Path(mounted).stat().st_mode & 0o004
        self.drills.append(report)
        passed = report["passed"] is True
        return (
            0,
            f"drill of set {report['backup_id']} recorded: {'PASSED' if passed else 'FAILED'}\n",
        )

    # -- what is asked without gcloud

    def get(self, target: str, headers: dict[str, str]) -> tuple[int, bytes]:
        path, query = urlsplit(target).path, urlsplit(target).query
        public = {role for member, role in self.roles if member == "allUsers"}
        stranger = "Authorization" not in headers
        with self.lock:
            if path.startswith("/computeMetadata/"):
                if headers.get("Metadata-Flavor") != "Google":
                    return 403, b""
                if path.endswith("/email"):
                    return 200, ACCOUNT.encode()
                return 200, b'{"access_token": "ya29.the-servers-token"}'
            if path.startswith("/secrets/v1/"):
                return self._ask_secret(path, headers)
            if path.startswith("/site/"):
                return self.site_status, b"MarkX"
            if path.startswith(f"/storage/v1/b/{BACKUPS}"):
                if headers.get("Authorization") != "Bearer ya29.the-founders-own-token":
                    return 403, b"{}"
                return 200, base64.b64encode(path.encode())
            assert stranger, target
            if path == "/media/" or path.startswith("/storage/"):
                assert "max-keys=1" in query or "maxResults=1" in query
                may = "roles/storage.objectViewer" in public
                return self.list_status or (200 if may else 403), b"<ListBucketResult/>"
            assert path.startswith("/media/"), target
            picture = self.pictures.get(unquote(path.removeprefix("/media/")))
            may = bool(public & {"roles/storage.objectViewer", "roles/storage.legacyObjectReader"})
            if self.picture_status and "objectViewer" not in " ".join(public):
                return self.picture_status, b""
            if not may:
                return 403, b""
            return (200, picture) if picture is not None else (404, b"")

    def _ask_secret(self, path: str, headers: dict[str, str]) -> tuple[int, bytes]:
        assert headers.get("Authorization") == "Bearer ya29.the-servers-token"
        found = re.fullmatch(
            rf"/secrets/v1/projects/{PROJECT}/secrets/([\w-]+)/versions/(\d+):access", path
        )
        assert found is not None, path
        if not self.server_reads:
            data = base64.b64encode(self.secrets[found.group(1)][-1].encode()).decode()
            return 200, json.dumps({"payload": {"data": data}}).encode()
        error = {"code": 403, "message": "Permission 'secretmanager.versions.access' denied",
                 "status": "PERMISSION_DENIED",
                 "details": [{"reason": self.server_reads, "domain": "iam.googleapis.com"}]}  # fmt: skip
        return 403, json.dumps({"error": error}).encode()


# What the drill does, seen from outside: it asks for a token, reads the store, tries to
# write (which must be refused), and writes its report. FAIL_DRILL lets it fail.
DRILL = """#!{python} -I
import json, os, sys, urllib.error, urllib.request
if sys.argv[1:4] != ["-m", "markx.backup", "drill"]:
    sys.exit("not the drill")
given = dict(zip(sys.argv[4:], sys.argv[5:]))
key = open(given["--recovery-key"]).read().strip()
assert key.startswith("MARKX-BACKUP-RECOVERY-KEY-1:"), "no key"
assert os.stat(given["--recovery-key"]).st_mode & 0o077 == 0
assert open(given["--signer"]).read().startswith("MARKX-BACKUP-SIGNER-1:")
assert "MARKX_ENV" not in os.environ and os.environ["PGHOST"] == "there"
store = os.environ["MARKX_BACKUP_DESTINATION_ENDPOINT_URL"]
assert store == os.environ["MARKX_GCS_METADATA_URL"]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
def ask(path, method="GET", data=None, **headers):
    request = urllib.request.Request(store + path, data=data, method=method, headers=headers)
    try:
        with opener.open(request) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
status, body = ask("/computeMetadata/v1/instance/service-accounts/default/token", **{{"Metadata-Flavor": "Google"}})
token = json.loads(body)["access_token"]
assert "ya29" not in token
bearer = {{"Authorization": "Bearer " + token}}
bucket = "/storage/v1/b/" + os.environ["MARKX_BACKUP_DESTINATION_BUCKET"]
seen = {{
    "read": ask(bucket + "/o?prefix=" + os.environ["MARKX_BACKUP_DESTINATION_PREFIX"], **bearer)[0],
    "delete": ask(bucket + "/o/x", "DELETE", **bearer)[0],
    "write": ask("/upload" + bucket + "/o?name=x", "POST", b"x", **bearer)[0],
    "another": ask("/storage/v1/b/markx-files-284929371615/o", **bearer)[0],
}}
passed = seen == {{"read": 200, "delete": 405, "write": 405, "another": 403}} and not os.path.exists(os.environ["TMPDIR"] + "/no")
if os.environ.get("MARKX_FAIL_DRILL") == "no report":
    sys.exit("backup settings refused: made up")
passed = passed and os.environ.get("MARKX_FAIL_DRILL") != "failed"
json.dump({{"kind": "offsite", "backup_id": "20261224T230000Z-3fa2c1d0", "passed": passed, "seen": seen}},
          open(given["--report"], "w"))
print("DRILL PASSED" if passed else "DRILL FAILED: made up")
sys.exit(0 if passed else 1)
"""


def remove(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
