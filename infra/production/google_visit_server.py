"""The server's half of "One visit to Google Cloud" (D-152).

`google_visit.py`, in the founder's Google Cloud Shell, sends this file over
`gcloud compute ssh` and runs it as root on markx-server, one command at a
time. Nothing of it stays on the server. What it is given comes through its
standard input as JSON, never on a command line; its answer is the one line
that starts with `MARKX-ANSWER:`, JSON again.

    facts           the site's address, the running release, which recovery
                    keys lie here, whether email is set up. No secret.
    give-key        the content of one recovery key: the only command whose
                    answer is a secret. The visit never prints it.
    try-secret      as this server's own Google account, ask Secret Manager
                    for the key's copy, and say what Google answered. The
                    copy itself, should it come, is thrown away unread.
    take-key-away   remove one recovery key, only when it is still the very
                    one the visit has a proven copy of
    new-secrets     a new bot token, a new app password: written, tried,
                    and put back when Telegram or the mail server refuses
    record-drill    enter the report of a drill run on another machine

Only the Python of Ubuntu itself is used (3.12), and Docker through the
release that runs here, as `deploy.sh` does.
"""

# Fixed addresses (S310), fixed programs (S603, S607), and one answer on the screen (T201).
# ruff: noqa: S310, S603, S607, T201

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ANSWER = "MARKX-ANSWER:"
KEY_LABEL = "MARKX-BACKUP-RECOVERY-KEY-1:"
PUBLIC_LABEL = "MARKX-BACKUP-PUBLIC-KEY-1:"
KEY_NAME = re.compile(r"recovery-([0-9]{8}T[0-9]{6}Z)\.key")
TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{30,64}")
GOOGLE_PASSWORD = re.compile(r"[a-z]{16}", re.IGNORECASE)
EMAIL = re.compile(r"[^\s@'\"\\]{1,64}@[A-Za-z0-9.-]{3,190}")
# `sudo` hands over none of the caller's settings, so on the real server these
# two are always empty; only the tests, which use no sudo, set them.
ROOT = Path(os.environ.get("MARKX_VISIT_TEST_ROOT") or "/")
METADATA = os.environ.get("MARKX_VISIT_TEST_METADATA") or "http://169.254.169.254"
SECRET_MANAGER = (
    os.environ.get("MARKX_VISIT_TEST_SECRETS") or "https://secretmanager.googleapis.com"
)

CONFIG = ROOT / "etc/markx"
RECOVERY = ROOT / "root/markx-recovery"
CODE = ROOT / "opt/markx"


class Refused(Exception):
    """This command stops. `code` is a fixed word, safe to show anywhere."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


# -- the settings files, as launch.sh reads and writes them -----------------------------------


def get_line(path: Path, key: str) -> str:
    """The value of KEY, without quotes around it; "" when there is none."""
    if not path.is_file():
        return ""
    value = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def write_whole(path: Path, content: bytes) -> None:
    """The whole file at once: never half of it, and with its own owner and mode."""
    before = path.stat() if path.exists() else None
    handle, name = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, (before.st_mode & 0o777) if before else 0o600)
        if before:
            os.chown(name, before.st_uid, before.st_gid)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


def set_lines(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left, whole = dict(values), []
    for line in lines:
        key = line.split("=", 1)[0]
        if key not in values:
            whole.append(line)
        elif key in left:
            whole.append(f"{key}={left.pop(key)}")
    whole += [f"{key}={value}" for key, value in left.items()]
    write_whole(path, ("\n".join(whole) + "\n").encode())


# -- the release that runs here ---------------------------------------------------------------


def last_release() -> str:
    release = ""
    with contextlib.suppress(OSError):
        for line in (CONFIG / "releases.log").read_text(encoding="utf-8").splitlines():
            words = line.split()
            if len(words) >= 3 and words[1] in ("deploy", "rollback", "auto-rollback"):
                release = words[2]
    return release


def run(
    words: list[str], *, timeout: int = 600, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            words, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
            errors="replace", check=False, env={**os.environ, **(env or {})},
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(words, 124, "", "it took too long")
    except OSError as exc:
        return subprocess.CompletedProcess(words, 127, "", f"{type(exc).__name__}")


def compose(*words: str, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    release = last_release()
    if not release:
        raise Refused("no_release")
    return run(
        ["docker", "compose", "-f", str(CODE / "infra/production/compose.yaml"),
         "--env-file", str(CONFIG / "compose.env"), *words],
        timeout=timeout, env={"MARKX_RELEASE": release},
    )  # fmt: skip


def deploy_sh(*words: str, timeout: int = 900) -> subprocess.CompletedProcess[str]:
    return run(
        [str(CODE / "infra/production/deploy.sh"), *words],
        timeout=timeout, env={"MARKX_COMPOSE_ENV": str(CONFIG / "compose.env")},
    )  # fmt: skip


# -- facts ------------------------------------------------------------------------------------


def _masked(address: str) -> str:
    name, _, domain = address.partition("@")
    return f"{name[:1]}***@{domain}" if domain else ""


def _public_half(raw: bytes) -> bytes:
    """The X25519 public key of a private one, by openssl (as launch.sh makes them)."""
    der = bytes.fromhex("302e020100300506032b656e04220420") + raw
    done = subprocess.run(
        ["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
        input=der, capture_output=True, timeout=30, check=False,
    )  # fmt: skip
    return done.stdout[-32:] if done.returncode == 0 else b""


def _raw(text: str, label: str) -> bytes:
    text = text.strip()
    if not text.startswith(label):
        return b""
    try:
        raw = base64.b64decode(text[len(label) :], validate=True)
    except ValueError:
        return b""
    return raw if len(raw) == 32 else b""


def _metadata(path: str) -> str:
    request = urllib.request.Request(
        f"{METADATA}/computeMetadata/v1/{path}", headers={"Metadata-Flavor": "Google"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=10) as answer:
        return str(answer.read(1_000_000).decode())


def facts(_given: dict[str, Any]) -> dict[str, Any]:
    if not (CONFIG / "compose.env").is_file():
        raise Refused("markx_is_not_here")
    api, compose_env = CONFIG / "api.env", CONFIG / "compose.env"
    release = last_release()
    commit = ""
    if release:
        found = run(
            ["git", "-c", "safe.directory=*", "-C", str(CODE), "rev-parse", "--verify",
             "--quiet", f"{release}^{{commit}}"], timeout=30,
        )  # fmt: skip
        commit = found.stdout.strip() if found.returncode == 0 else ""
    current = b""
    with contextlib.suppress(OSError):
        current = _raw((CONFIG / "backup-public.key").read_text(), PUBLIC_LABEL)
    keys = []
    for path in sorted(RECOVERY.glob("recovery-*.key")) if RECOVERY.is_dir() else []:
        raw = _raw(path.read_text(encoding="utf-8", errors="replace"), KEY_LABEL)
        if KEY_NAME.fullmatch(path.name) and raw:
            keys.append({"name": path.name,
                         "opens_todays_backups": bool(current) and _public_half(raw) == current})  # fmt: skip
        else:
            keys.append({"name": path.name, "unreadable": True})
    signers = []
    for path in sorted(RECOVERY.glob("signer-public-*.key")) if RECOVERY.is_dir() else []:
        signers.append(path.read_text(encoding="utf-8", errors="replace").strip())
    account = ""
    with contextlib.suppress(OSError, ValueError):
        account = _metadata("instance/service-accounts/default/email").strip()
    return {
        "host": get_line(compose_env, "MARKX_SITE_HOSTNAME"),
        "release": release,
        "commit": commit,
        "keys": keys,
        "signers": signers,
        "backup_prefix": get_line(CONFIG / "backup.env", "MARKX_BACKUP_DESTINATION_PREFIX"),
        "account": account,
        "mailbox": _masked(get_line(api, "MARKX_EMAIL_ADDRESS")),
        "bot": get_line(api, "MARKX_TELEGRAM_BOT_USERNAME"),
    }


# -- the key that opens the backups -----------------------------------------------------------


def _key_file(name: object) -> Path:
    if not isinstance(name, str) or not KEY_NAME.fullmatch(name):
        raise Refused("no_such_key")
    path = RECOVERY / name
    if path.is_symlink() or not path.is_file():
        raise Refused("no_such_key")
    return path


def give_key(given: dict[str, Any]) -> dict[str, Any]:
    text = _key_file(given.get("name")).read_text(encoding="utf-8").strip()
    if not _raw(text, KEY_LABEL):
        raise Refused("key_unreadable")
    return {"key": text}


def try_secret(given: dict[str, Any]) -> dict[str, Any]:
    """What Google answers this server when it asks for the copy. The words
    are Google's own (`reason`); the copy itself is never read or kept."""
    project, secret, version = (str(given.get(k, "")) for k in ("project", "secret", "version"))
    if not re.fullmatch(r"[a-z0-9-]{4,40}", project) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,255}", secret
    ):
        raise Refused("bad_question")
    if not version.isdigit():
        raise Refused("bad_question")
    try:
        token = json.loads(_metadata("instance/service-accounts/default/token"))["access_token"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Refused("no_token_from_google") from None
    request = urllib.request.Request(
        f"{SECRET_MANAGER}/v1/projects/{project}/secrets/{secret}/versions/{version}:access",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return {"status": answer.status, "reason": ""}
    except urllib.error.HTTPError as exc:
        reason = ""
        with contextlib.suppress(ValueError, OSError, AttributeError, TypeError):
            error = json.loads(exc.read(100_000)).get("error") or {}
            reasons = [d.get("reason") for d in error.get("details") or [] if isinstance(d, dict)]
            reason = next((r for r in reasons if isinstance(r, str)), "")
            said = str(error.get("message") or "")
            if not reason and "secretmanager.versions.access" in said and "denied" in said:
                reason = "IAM_PERMISSION_DENIED"
        return {"status": exc.code, "reason": reason[:80]}
    except OSError:
        raise Refused("google_unreachable") from None


def take_key_away(given: dict[str, Any]) -> dict[str, Any]:
    path = _key_file(given.get("name"))
    here = hashlib.sha256(path.read_text(encoding="utf-8").strip().encode()).hexdigest()
    if not hmac.compare_digest(here, str(given.get("sha256", ""))):
        raise Refused("another_key_lies_here")
    if shutil.which("shred"):
        run(["shred", "-u", str(path)], timeout=60)
    path.unlink(missing_ok=True)
    if path.exists():
        raise Refused("the_key_is_still_here")
    return {"gone": path.name}


# -- new secrets ------------------------------------------------------------------------------


def _last_words(done: subprocess.CompletedProcess[str], hide: list[str]) -> str:
    """The line that says why, without any of the secrets and without MarkX's own log."""
    lines = [
        line.strip()
        for line in (done.stdout + "\n" + done.stderr).splitlines()
        if line.strip() and not line.lstrip().startswith("{")
    ]
    for wanted in ("NOT SENT", "NOT CERTAIN", "FAILED", "rror"):
        for line in lines:
            if wanted in line:
                return _without(line, hide)
    return _without(lines[-1], hide) if lines else f"exit {done.returncode}"


def _without(text: str, hide: list[str]) -> str:
    for secret in hide:
        if secret:
            text = text.replace(secret, "***")
    text = TOKEN.sub("***", text)
    text = EMAIL.sub("<email>", text)
    return "".join(c for c in text if c.isprintable())[:300]


def new_secrets(given: dict[str, Any]) -> dict[str, Any]:
    """Everything in this one command, so that a lost connection leaves either
    the new secrets, proven, or the old ones: it does not stop when the
    connection does."""
    token = str(given.get("bot_token") or "")
    password = re.sub(r"\s", "", str(given.get("app_password") or ""))
    mailbox = str(given.get("mailbox") or "").strip()
    send_to = str(given.get("send_to") or "").strip()
    if token and not TOKEN.fullmatch(token):
        raise Refused("not_a_bot_token")
    if password and not GOOGLE_PASSWORD.fullmatch(password):
        raise Refused("not_an_app_password")
    if password and not EMAIL.fullmatch(send_to):
        raise Refused("not_an_email_address")
    if mailbox and not EMAIL.fullmatch(mailbox):
        raise Refused("not_an_email_address")
    if not token and not password:
        raise Refused("nothing_to_change")
    api, token_file = CONFIG / "api.env", CONFIG / "secrets/telegram-bot-token"
    if not api.is_file():
        raise Refused("markx_is_not_here")
    if password and not (mailbox or get_line(api, "MARKX_EMAIL_ADDRESS")):
        raise Refused("no_mailbox")
    old_api = api.read_bytes()
    old_token_file = token_file.read_bytes() if token_file.is_file() else None
    hide = [token, password]
    answer: dict[str, Any] = {"bot": "kept", "email": "kept", "restarted": False}

    def put_back() -> None:
        write_whole(api, old_api)
        if old_token_file is not None:
            write_whole(token_file, old_token_file)
        elif token_file.is_file():
            token_file.unlink()

    done = False
    try:
        if token:
            before = api.read_bytes()
            set_lines(api, {"MARKX_TELEGRAM_BOT_TOKEN": token})
            asked = compose("run", "--rm", "--no-deps", "-T", "api",
                            "python", "-m", "markx.ops.telegram_setup", "whoami")  # fmt: skip
            name = re.search(r"^username=(\w+)$", asked.stdout, re.MULTILINE)
            ours = get_line(api, "MARKX_TELEGRAM_BOT_USERNAME")
            if asked.returncode != 0 or not name:
                write_whole(api, before)
                answer["bot"], answer["bot_why"] = "put_back", _last_words(asked, hide)
            elif ours and name.group(1).lower() != ours.lower():
                write_whole(api, before)
                answer["bot"] = "put_back"
                answer["bot_why"] = f"it is the token of @{name.group(1)}, not of @{ours}"
            else:
                if token_file.parent.is_dir():  # launch.sh takes the token from here
                    write_whole(token_file, (token + "\n").encode())
                answer["bot"] = "new"
        if password:
            before = api.read_bytes()
            lines = {"MARKX_EMAIL_SMTP_PASSWORD": f"'{password}'"}
            if mailbox:
                lines["MARKX_EMAIL_ADDRESS"] = f"'{mailbox}'"
            if not get_line(api, "MARKX_EMAIL_SMTP_SERVER"):
                lines["MARKX_EMAIL_SMTP_SERVER"] = "'smtp.gmail.com'"
            if not get_line(api, "MARKX_EMAIL_SMTP_PORT"):
                lines["MARKX_EMAIL_SMTP_PORT"] = "'587'"
            set_lines(api, lines)
            tried = deploy_sh("email-test", send_to)
            if tried.returncode != 0:
                write_whole(api, before)
                answer["email"], answer["email_why"] = "put_back", _last_words(tried, hide)
            else:
                answer["email"] = "new"
        if "new" in (answer["bot"], answer["email"]):
            _start_and_ask(answer, hide)
        done = True
    finally:
        if not done:
            put_back()
            with contextlib.suppress(Refused):
                compose("up", "-d", "--no-deps", "--no-build", "--wait", "api", "worker")
    if answer["restarted"]:
        copied = deploy_sh("escrow-secrets")
        answer["secrets_copy"] = "made" if copied.returncode == 0 else "failed"
    return answer


def _start_and_ask(answer: dict[str, Any], hide: list[str]) -> None:
    """The parts that use the secrets, started with them, and asked once more."""
    started = compose("up", "-d", "--no-deps", "--no-build", "--wait", "api", "worker")
    if started.returncode != 0:
        raise Refused("api_did_not_start", _last_words(started, hide))
    answer["restarted"] = True
    if answer["bot"] == "new":
        hook = compose("exec", "-T", "api", "python", "-m", "markx.ops.telegram_setup", "webhook")
        if hook.returncode != 0:
            raise Refused("telegram_refused_the_address", _last_words(hook, hide))


# -- the drill's result -----------------------------------------------------------------------


def record_drill(given: dict[str, Any]) -> dict[str, Any]:
    report = given.get("report")
    if not isinstance(report, dict):
        raise Refused("no_report")
    folder = Path(tempfile.mkdtemp(prefix="markx-drill-"))
    try:
        # The report holds no secret; the backup container reads it as its own user.
        folder.chmod(0o755)
        path = folder / "drill.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        path.chmod(0o644)
        done = compose(
            "run", "--rm", "--no-deps", "-T", "-v", f"{path}:/run/drill.json:ro", "backup",
            "python", "-m", "markx.backup", "record-drill", "--report", "/run/drill.json",
        )  # fmt: skip
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if "recorded: PASSED" in done.stdout and done.returncode == 0:
        return {"recorded": "passed"}
    if "recorded: FAILED" in done.stdout:
        return {"recorded": "failed", "why": _last_words(done, [])}
    raise Refused("not_recorded", _last_words(done, []))


COMMANDS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "facts": facts,
    "give-key": give_key,
    "try-secret": try_secret,
    "take-key-away": take_key_away,
    "new-secrets": new_secrets,
    "record-drill": record_drill,
}


def main(argv: list[str]) -> int:
    # A phone loses its connection easily: what was begun here ends here.
    for name in (signal.SIGHUP, signal.SIGPIPE, signal.SIGTERM):
        signal.signal(name, signal.SIG_IGN)
    os.umask(0o077)
    answer: dict[str, Any]
    try:
        given = json.loads(sys.stdin.read() or "{}")
        answer = {"ok": True, **COMMANDS[argv[0]](given)}
    except Refused as exc:
        answer = {"ok": False, "code": exc.code, "detail": exc.detail}
    except Exception as exc:
        # The kind alone: an exception's own words might hold what it was given.
        answer = {"ok": False, "code": "unexpected", "detail": type(exc).__name__}
    with contextlib.suppress(OSError):
        print(f"{ANSWER}{json.dumps(answer)}", flush=True)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
