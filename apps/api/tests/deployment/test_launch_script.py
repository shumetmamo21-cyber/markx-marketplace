"""infra/production/launch.sh, piece by piece (D-111).

The whole script runs, twice, as root, against real containers and stand-ins
for Google, Telegram and Let's Encrypt, in the production rehearsal
(infra/production/rehearsal/rehearse.sh). Here its parts are called one by
one, sourced as the deploy.sh tests do: the rehearsal-only settings are
refused on a real run; a setting or secret is made once and never
overwritten; the backup keys it makes are the ones MarkX's own code reads;
the address is the sslip.io name of the server's IP (item 4); the token file
must be root's alone and is never printed; and the three buckets are asked
of Google (the stand-in) with the machine's own token, never a key.

Tests that need root (file owners) are skipped elsewhere; CI's rehearsal
runs the script as root.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from markx.backup import crypto
from markx.core.brand import BRAND
from tests.standins.gcs import ADD, READ, GCSStandIn

ROOT = Path(__file__).resolve().parents[4]
LAUNCH = ROOT / "infra" / "production" / "launch.sh"
DEPLOYMENT_MD = ROOT / "docs" / "DEPLOYMENT.md"
TOKEN = "7000000001:TEST-ONLY-AAbbCCddEEffGGhhIIjjKKllMM"
ETHIOPIC = re.compile("[\u1200-\u137f]")
as_root = pytest.mark.skipif(
    os.geteuid() != 0, reason="sets file owners, as root does on the server"
)


def _bash(script: str, *, env: dict[str, str] | None = None,
          rehearsal: bool = True) -> subprocess.CompletedProcess[str]:  # fmt: skip
    """Source launch.sh, then run `script` with its functions."""
    environment = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/root"),
                   "NO_PROXY": "*", "no_proxy": "*", **(env or {})}  # fmt: skip
    if rehearsal:
        environment["MARKX_LAUNCH_REHEARSAL"] = "1"
    return subprocess.run(["bash", "-c", f"source {shlex.quote(str(LAUNCH))}\n{script}"],
                          env=environment, capture_output=True, text=True, timeout=120,
                          check=False)  # fmt: skip


def test_the_rehearsals_settings_are_refused_on_a_real_run() -> None:
    for knob in ("MARKX_LAUNCH_STORAGE_URL", "MARKX_LAUNCH_METADATA_URL", "MARKX_COMPOSE_OVERRIDE",
                 "MARKX_LAUNCH_ENV", "MARKX_CERTBOT_COMMAND", "MARKX_LAUNCH_SKIP_DNS_CHECK"):  # fmt: skip
        done = _bash("echo sourced", env={knob: "http://elsewhere"}, rehearsal=False)
        assert done.returncode == 1, knob
        assert f"launch: STOPPED: {knob} is for the rehearsal only" in done.stderr
        assert "ለልምምዱ ብቻ ነው" in done.stderr
    assert _bash("echo sourced", rehearsal=False).stdout.strip() == "sourced"


def test_the_address_is_the_sslip_io_name_of_the_servers_ip() -> None:
    shown = 'echo "$host $origin $files_bucket $pictures_bucket $backups_bucket $media_origin"'
    env = {
        "MARKX_LAUNCH_IP": "35.234.81.91",
        "MARKX_LAUNCH_SKIP_DNS_CHECK": "1",
        "MARKX_LAUNCH_PROJECT_NUMBER": "284929371615",
    }
    done = _bash(f"find_the_address; {shown}", env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [
        "35-234-81-91.sslip.io", "https://35-234-81-91.sslip.io",
        "markx-files-284929371615", "markx-pictures-284929371615", "markx-backups-284929371615",
        "https://markx-pictures-284929371615.storage.googleapis.com",
    ]  # fmt: skip
    refused = _bash("find_the_address", env={"MARKX_LAUNCH_IP": "not-an-ip",
                                            "MARKX_LAUNCH_SKIP_DNS_CHECK": "1"})  # fmt: skip
    assert refused.returncode == 1
    assert "public address could not be read" in refused.stderr


def test_a_name_that_does_not_resolve_to_the_server_is_refused_before_lets_encrypt(
    tmp_path: Path,
) -> None:
    # A `getent` that resolves nothing, as with sslip.io out of reach.
    getent = tmp_path / "getent"
    getent.write_text("#!/bin/sh\nexit 2\n")
    getent.chmod(0o755)
    env = {
        "MARKX_LAUNCH_IP": "203.0.113.7",
        "MARKX_LAUNCH_PROJECT_NUMBER": "284929371615",
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
    }
    done = _bash("find_the_address", env=env)
    assert done.returncode == 1
    assert "203-0-113-7.sslip.io does not resolve to 203.0.113.7" in done.stderr


@as_root
def test_a_setting_is_made_once_and_never_overwritten(tmp_path: Path) -> None:
    env_file = tmp_path / "api.env"
    script = f"""
        file={shlex.quote(str(env_file))}
        ensure_line "$file" MARKX_SECRET_KEY "$(random_secret)"
        first="$(get_line "$file" MARKX_SECRET_KEY)"
        ensure_line "$file" MARKX_SECRET_KEY "$(random_secret)"
        ensure_line "$file" MARKX_EMPTY ""
        ensure_line "$file" MARKX_EMPTY "something"
        set_line "$file" MARKX_TELEGRAM_BOT_TOKEN one
        set_line "$file" MARKX_TELEGRAM_BOT_TOKEN two
        [[ "$(get_line "$file" MARKX_SECRET_KEY)" == "$first" ]] && echo same
        printf '%s\\n' "${{created[@]}}"
    """
    done = _bash(script)
    assert done.returncode == 0, done.stderr
    lines = env_file.read_text().splitlines()
    assert [line.split("=", 1)[0] for line in lines] == [
        "MARKX_SECRET_KEY", "MARKX_EMPTY", "MARKX_TELEGRAM_BOT_TOKEN",
    ]  # fmt: skip
    assert "MARKX_EMPTY=" in lines
    assert "MARKX_TELEGRAM_BOT_TOKEN=two" in lines  # the token follows its file
    assert done.stdout.splitlines()[0] == "same"
    # What was made is named, never shown.
    assert done.stdout.splitlines()[1:] == ["api.env: MARKX_SECRET_KEY", "api.env: MARKX_EMPTY"]
    secret = lines[0].split("=", 1)[1]
    assert len(secret) == 48
    assert all(c in "0123456789abcdef" for c in secret)
    assert secret not in done.stdout + done.stderr
    assert (env_file.stat().st_mode & 0o777, env_file.stat().st_uid) == (0o600, 0)


def test_the_keys_it_makes_are_the_ones_markx_reads(tmp_path: Path) -> None:
    script = f"""
        d={shlex.quote(str(tmp_path))}
        raw_keypair X25519 MARKX-BACKUP-RECOVERY-KEY-1 MARKX-BACKUP-PUBLIC-KEY-1 "$d/recovery.key" "$d/public.key"
        raw_keypair ED25519 MARKX-BACKUP-SIGNING-KEY-1 MARKX-BACKUP-SIGNER-1 "$d/signing.key" "$d/signer.key"
        fernet_key > "$d/fernet"
    """
    done = _bash(script)
    assert done.returncode == 0, done.stderr
    recipient = crypto.load_recipient(tmp_path / "public.key")
    recovery = crypto.load_recovery(tmp_path / "recovery.key")
    signing = crypto.load_signing(tmp_path / "signing.key")
    signer = crypto.load_signer(tmp_path / "signer.key")
    assert recovery.recipient.key_id == recipient.key_id
    assert signing.signer.key_id == signer.key_id
    Fernet((tmp_path / "fernet").read_text().strip().encode())  # a real Fernet key


@pytest.fixture
def token_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "secrets"
    folder.mkdir(mode=0o700)
    return folder


@as_root
def test_the_token_file_must_be_roots_alone_and_is_never_printed(token_dir: Path) -> None:
    token = token_dir / "telegram-bot-token"
    env = {"MARKX_LAUNCH_TOKEN_FILE": str(token)}
    missing = _bash("read_the_token", env=env)
    assert missing.returncode == 1
    assert "place the Telegram bot token in" in missing.stderr
    token.write_text(TOKEN + "\n")
    token.chmod(0o644)
    loose = _bash("read_the_token", env=env)
    assert loose.returncode == 1
    assert "readable by root only (mode 600), not 644" in loose.stderr
    token.chmod(0o600)
    token_dir.chmod(0o755)
    assert "must be root's only (mode 700)" in _bash("read_the_token", env=env).stderr
    token_dir.chmod(0o700)
    read = _bash(
        'read_the_token; [[ "$token" == ' + shlex.quote(TOKEN) + " ]] && echo read", env=env
    )
    assert read.returncode == 0, read.stderr
    assert read.stdout.strip() == "read"
    token.write_text("not a token\n")
    wrong = _bash("read_the_token", env=env)
    assert wrong.returncode == 1
    assert "does not hold a Telegram bot token" in wrong.stderr
    for done in (missing, loose, read, wrong):
        assert TOKEN not in done.stdout + done.stderr


@pytest.fixture
def google() -> Iterator[GCSStandIn]:
    standin = GCSStandIn()
    standin.add_bucket("markx-files-284929371615")
    standin.add_bucket("markx-pictures-284929371615", public=True)
    standin.add_bucket("markx-backups-284929371615", permissions=ADD | READ, retention_days=44)
    standin.external_ip = "35.234.81.91"
    standin.project_number = "284929371615"
    standin.start()
    try:
        yield standin
    finally:
        standin.stop()


def _google_env(standin: GCSStandIn, tmp_path: Path) -> dict[str, str]:
    return {"MARKX_LAUNCH_METADATA_URL": standin.base_url,
            "MARKX_LAUNCH_STORAGE_URL": standin.base_url,
            "MARKX_LAUNCH_SKIP_DNS_CHECK": "1",
            "MARKX_LAUNCH_LOG_DIR": str(tmp_path)}  # fmt: skip


def test_the_three_buckets_are_asked_of_google_with_the_machines_own_token(
    google: GCSStandIn, tmp_path: Path
) -> None:
    script = (
        'log_file="$MARKX_LAUNCH_LOG_DIR/test.log"; find_the_address; check_google; echo "$host"'
    )
    done = _bash(script, env=_google_env(google, tmp_path))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "35-234-81-91.sslip.io"  # the IP from the metadata server
    asked = [
        path
        for _, path, authorized in google.requests
        if path.startswith("/storage/") and authorized
    ]
    assert asked == [f"/storage/v1/b/markx-{name}-284929371615/o"
                     for name in ("files", "pictures", "backups")]  # fmt: skip
    assert google.unknown_tokens == 0
    token = next(iter(google.tokens))
    assert token not in done.stdout + done.stderr


def test_a_missing_pictures_bucket_stops_the_launch_and_says_how_to_make_it(
    google: GCSStandIn, tmp_path: Path
) -> None:
    del google.buckets["markx-pictures-284929371615"]
    script = 'log_file="$MARKX_LAUNCH_LOG_DIR/test.log"; find_the_address; check_google'
    done = _bash(script, env=_google_env(google, tmp_path))
    assert done.returncode == 1
    assert "the pictures bucket gs://markx-pictures-284929371615 does not answer" in done.stderr
    assert "gcloud storage buckets create gs://markx-pictures-284929371615" in done.stdout
    # D-145: everybody may open a picture by its address, and nobody may list them.
    assert "--member=allUsers --role=roles/storage.legacyObjectReader" in done.stdout
    assert "storage.objectViewer" not in done.stdout
    assert "nobody list the pictures" in done.stdout


def test_a_server_that_may_only_read_storage_is_stopped_before_anything_changes(
    google: GCSStandIn, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tests.standins.gcs as standin_module

    real = standin_module._Handler._metadata

    def read_only(handler: standin_module._Handler, path: str) -> None:
        if path.endswith("/scopes"):
            return handler._send(200, b"https://www.googleapis.com/auth/devstorage.read_only\n",
                                 headers={"Metadata-Flavor": "Google"})  # fmt: skip
        real(handler, path)

    monkeypatch.setattr(standin_module._Handler, "_metadata", read_only)
    script = 'log_file="$MARKX_LAUNCH_LOG_DIR/test.log"; find_the_address; check_google'
    done = _bash(script, env=_google_env(google, tmp_path))
    assert done.returncode == 1
    assert "access scopes do not let it write to Cloud Storage" in done.stderr


def test_the_documented_launch_command_is_the_one_in_the_script() -> None:
    header = LAUNCH.read_text().splitlines()
    command = next(
        line.removeprefix("#   ") for line in header if line.startswith("#   sudo bash -c")
    )
    assert command in DEPLOYMENT_MD.read_text()
    assert (
        "git clone --quiet --branch main https://github.com/shumetmamo21-cyber/markx-marketplace.git /opt/markx"
        in command
    )
    assert command.endswith("/opt/markx/infra/production/launch.sh'")


def test_every_step_and_every_stop_is_said_in_english_and_amharic() -> None:
    """The founder's rule for D-111: every new message in English and Amharic."""
    joined = LAUNCH.read_text().replace("\\\n", " ").splitlines()
    steps = [line for line in joined if re.match(r"\s*step \"", line)]
    stops = [line[line.index("fail \"") :] for line in joined
             if "fail \"" in line and not line.lstrip().startswith("#")]  # fmt: skip
    assert len(steps) >= 12
    assert len(stops) >= 20
    for call in steps:
        english, amharic = shlex.split(call.strip())[1:]
        assert not ETHIOPIC.search(english), call
        assert ETHIOPIC.search(amharic), call
    for call in stops:
        assert ETHIOPIC.search(call), call  # the Amharic follows the English
    # Every note the summary prints has its Amharic twin, set in the same place.
    text = LAUNCH.read_text()
    for note in ("site", "certificate", "check", "backup", "telegram", "alerts"):
        english = len(re.findall(rf"\b{note}_note\+?=", text))
        assert english, note
        assert len(re.findall(rf"\b{note}_am\+?=", text)) >= english, note


def test_the_summary_is_said_again_in_amharic_line_by_line(tmp_path: Path) -> None:
    (tmp_path / "compose.env").write_text("MARKX_BOT_CHECK_PROVIDER=off\n")
    recovery = tmp_path / "recovery"
    recovery.mkdir()
    (recovery / "recovery-test.key").write_text("not a key\n")
    script = f"""
      compose_env={tmp_path}/compose.env recovery_dir={recovery} config_dir={tmp_path}
      log_file={tmp_path}/launch.log origin=https://35-234-81-91.sslip.io release=0123456789ab
      launch_branch=main created=(a b) files_bucket=markx-files-1 pictures_bucket=markx-pictures-1
      media_origin=https://markx-pictures-1.storage.googleapis.com
      images_note="READY-MADE: proved" images_am="በGitHub የተዘጋጁ፣ የተረጋገጠ"
      site_note="ready over HTTPS" site_am="በHTTPS ዝግጁ ነው"
      certificate_note="issued now" certificate_am="አሁን ተሰጥቷል"
      check_note=PASSED check_am=አልፏል
      backup_note="a verified set in gs://b" backup_am="የተረጋገጠ ምትኬ በgs://b ውስጥ አለ"
      telegram_note="webhook set for @markx_bot" telegram_am="ዌብሁኩ ለ@markx_bot ተዘጋጅቷል"
      alerts_note="ON: they reach a Telegram chat" alerts_am="በርተዋል፦ ይደርሳሉ"
      summary
    """
    done = _bash(script)
    assert done.returncode == 0, done.stderr
    english, amharic = done.stdout.split(f"{BRAND} launch: DONE", 1)[1].split("\n\n", 1)
    english_items = [line for line in english.splitlines()[1:] if line[2:3].strip()]
    amharic_items = [line for line in amharic.splitlines() if line[2:3].strip()]
    assert len(english_items) == len(amharic_items) == 15
    assert all(ETHIOPIC.search(line.split()[0]) for line in amharic_items), amharic_items
    for said in ("https://35-234-81-91.sslip.io", "በGitHub የተዘጋጁ", "በHTTPS ዝግጁ ነው", "አሁን ተሰጥቷል", "አልፏል",
                 "ጠፍቷል (የመሥራቹ የማስጀመሪያ ውሳኔ፣ ጊዜያዊ P-111-1)", "gs://markx-files-1",
                 "የተረጋገጠ ምትኬ በgs://b ውስጥ አለ", "ዌብሁኩ ለ@markx_bot ተዘጋጅቷል", "በርተዋል፦ ይደርሳሉ",
                 "2 ቅንብሮችና ሚስጥሮች", "recovery-test.key", "የመጀመሪያውን የሠራተኛ መለያ"):  # fmt: skip
        assert said in amharic, said
