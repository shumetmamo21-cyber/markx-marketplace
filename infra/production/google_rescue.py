"""The machine is gone (D-198): the way back, from the founder's phone.

The founder opens Google Cloud Shell and pastes one line (docs/runbooks/the-machine-is-gone.md). It says
what each step costs and asks before it, in Amharic and English:

    1. look      is the server really gone? Often starting it again is enough, and costs nothing
    2. away      the old server, if there is one, is stopped, called markx-server-lost and gives its
                 number away. It is not deleted: nothing of it is lost
    3. new       a new server at the same number
    4. back      on it: the newest version, the settings, and the database up to the last minutes, all
                 from Google's own stores (rescue.sh)

What it needs is the key that opens the backups: from Secret Manager, where the visit to Google Cloud put
it, or from the founder's paper. It goes to the new server through the encrypted connection, lies in that
server's memory for some minutes, and is never printed or kept.

Every step can be done again: what is there already is looked at first. Whatever a step changed before it
failed is put back. The words, the questions and the way to Google are those of `google_visit.py`, which
lies beside this file.
"""

# As in google_visit.py: it prints and calls gcloud by name; that is all it is for.
# ruff: noqa: S603

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
from typing import Any

import google_visit as visit
from google_visit import BRAND, BRAND_AM, SERVER, ZONE, Leave, Trouble, Visit

REGION = visit.REGION
LOST = f"{SERVER}-lost"
# The number the site has had since its first day, and the server as it was made (docs/DEPLOYMENT.md): only
# used when there is no old server left that could be asked.
NUMBER = "35.234.81.91"
MACHINE = "e2-small"
DISK_GB = 30
# Read on Google's own pages on this day, for Frankfurt, a month of 730 hours.
PRICES_READ = "2026-12-31"
MACHINE_PRICES = "https://cloud.google.com/compute/vm-instance-pricing"
A_MONTH = {"e2-small": 15.76, "e2-medium": 31.51, "e2-standard-2": 63.02, "e2-standard-4": 126.05}
DISK_A_GB = 0.12
READY = "/api/v1/healthz/ready"

# What the new server is told: the programs from Ubuntu, the code, and then rescue.sh by itself, so that a
# phone that loses the connection stops nothing; whoever pastes the line again looks on.
ON_THE_SERVER = r"""
set -eu
umask 077
memory=/run/markx-key; given=$memory/given.json; said=/var/log/markx/rescue-now.txt; mark=/run/markx-rescue.pid
install -d -m 700 /var/log/markx
if ! { [ -f "$mark" ] && kill -0 "$(cat "$mark")" 2>/dev/null; }; then
  echo "== the programs that it needs, from Ubuntu / የሚያስፈልጉት ፕሮግራሞች ከUbuntu"
  export DEBIAN_FRONTEND=noninteractive
  if ! docker compose version >/dev/null 2>&1; then
    { apt-get -o DPkg::Lock::Timeout=300 update -q && apt-get -o DPkg::Lock::Timeout=300 install -y -q docker.io docker-compose-v2 docker-buildx git curl openssl certbot; } \
      < /dev/null > /var/log/markx/programs.txt 2>&1 || { tail -5 /var/log/markx/programs.txt; exit 1; }
    systemctl enable --now docker < /dev/null > /dev/null 2>&1
  fi
  [ -d /opt/markx/.git ] || (umask 022; git clone --quiet --branch main REPOSITORY /opt/markx < /dev/null)
  : > "$said"
  # Only now is the key taken: into a place in the memory that is never swapped to the disk, and whatever
  # happens until rescue.sh has it, it is gone.
  mountpoint -q "$memory" || { install -d -m 700 "$memory"
    mount -t tmpfs -o noswap,size=1m,mode=700 markx-key "$memory" 2>/dev/null || mount -t tmpfs -o size=1m,mode=700 markx-key "$memory"; }
  trap 'rm -f "$given"' EXIT
  cat > "$given"
  setsid nohup bash -c 'bash /opt/markx/infra/production/rescue.sh < "$0"; echo "RESCUE ENDED WITH $?"' "$given" > "$said" 2>&1 < /dev/null &
  echo $! > "$mark"; sleep 2; rm -f "$given"
fi
tail -n +1 -f --pid="$(cat "$mark")" "$said"
"""


STAYS = (
    "አዲሱ ሰርቨር አለ። ያንኑ መስመር እንደገና ይለጥፉ፤ ከቆመበት ይቀጥላል።",
    "The new server is there. Paste the same line again: it goes on from there.",
)


def _site(v: Visit, number: str) -> bool:
    """Whether the site answers a stranger at the address of this number."""
    v.at = "open the site"
    address = visit._setting("SITE", f"https://{number.replace('.', '-')}.sslip.io")
    return visit.stranger(f"{address}{READY}") == 200


def _machine(v: Visit, name: str) -> dict[str, Any] | None:
    there = v.must_json("look for the server", "compute", "instances", "list", f"--filter=name={name}", f"--zones={ZONE}")  # fmt: skip
    return next((one for one in there or [] if one.get("name") == name), None)


def _ways(machine: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        way for card in machine.get("networkInterfaces") or []
        for way in card.get("accessConfigs") or [] if way.get("natIP")
    ]  # fmt: skip


def _unfinished(machine: dict[str, Any] | None) -> bool:
    """Whether this is a new server on which not everything is back yet."""
    return ((machine or {}).get("labels") or {}).get("markx") == "rescue"


def _finished(v: Visit) -> None:
    """From now on it is the server, as any other: when it is lost one day, this helps again."""
    v.must("say that the new server is finished", "compute", "instances", "remove-labels", SERVER,
           "--labels=markx", f"--zone={ZONE}")  # fmt: skip


def _lost_ones(v: Visit) -> list[dict[str, Any]]:
    """The servers that were put away, the newest last: nothing is ever deleted here, so there may be
    more than one."""
    there: list[dict[str, Any]] = []
    while (one := _machine(v, _lost_name(len(there)))) is not None:
        there.append(one)
    return there


def _lost_name(before: int) -> str:
    return LOST if before == 0 else f"{LOST}-{before + 1}"


def _take_its_number(v: Visit, name: str, way: dict[str, Any]) -> None:
    v.must("take its number", "compute", "instances", "delete-access-config", name,
           f"--access-config-name={way.get('name') or 'external-nat'}", f"--zone={ZONE}", timeout=900)  # fmt: skip


def _last(text: object) -> str:
    return str(text or "").rsplit("/", 1)[-1]


# -- 1. is it really gone? ------------------------------------------------------------------


def look(v: Visit) -> tuple[dict[str, Any] | None, str]:
    """The old server, if there is one, and the number of the site. Ends the visit when the site
    works, or works again."""
    v.say("መጀመሪያ ሰርቨሩ በእርግጥ እንደጠፋ እመለከታለሁ።", "First I look whether the server is really gone.")
    v.switch_on("compute.googleapis.com")
    machine = _machine(v, SERVER)
    ways = _ways(machine) if machine else []
    number = str(ways[0]["natIP"]) if ways else NUMBER
    if machine is None:
        v.say(f"{SERVER} የሚባል ሰርቨር የለም።", f"There is no server called {SERVER}.")
        away = _lost_ones(v)[-1:]
        if not away:
            return None, _the_number(v)
        # This program was closed after it had put the old one away, or in the middle of that.
        v.say(f"የድሮው ሰርቨር አስቀድሞ ተነስቷል ({away[0]['name']})፤ አዲሱን እንደ እርሱ እሠራለሁ።",
              f"The old server was put away already ({away[0]['name']}); I make the new one like it.")  # fmt: skip
        ways = _ways(away[0])
        return away[0], str(ways[0]["natIP"]) if ways else _the_number(v)
    if _unfinished(machine) and machine.get("status") == "RUNNING" and _site(v, number):
        _finished(v)
        machine = {**machine, "labels": {}}
    if _unfinished(machine):
        if machine.get("status") != "RUNNING":
            v.say("አዲሱ ሰርቨር ቆሟል። ዋጋው ሲሠራ የተነገረው ነው።",
                  "The new server stands still. It costs what was said when it was made.")  # fmt: skip
            if not v.yes("አዲሱን ሰርቨር ላስነሳው?", "Shall I start the new server?"):
                raise Leave
            v.must("start the new server", "compute", "instances", "start", SERVER, f"--zone={ZONE}", timeout=900)  # fmt: skip
            number = str(next(iter(_ways(_machine(v, SERVER) or {})), {}).get("natIP") or number)
        v.say(
            "አዲሱ ሰርቨር አስቀድሞ ተሠርቷል፤ ከቆመበት እቀጥላለሁ።",
            "The new server is made already; I go on from there.",
        )
        v.stays = STAYS
        return machine, number
    state = str(machine.get("status"))
    if state == "RUNNING" and _site(v, number):
        v.say(
            "ሰርቨሩ አለ፣ ድረ-ገጹም ይመልሳል፦ ምንም አልጠፋም።",
            "The server is there and the site answers: nothing is lost.",
        )
        if not v.yes(
            "ቢሆንም ልቀጥልና አዲስ ሰርቨር ልሥራ?", "Shall I go on all the same, and make a new server?"
        ):
            raise Leave
        return machine, number
    v.say(f"ሰርቨሩ አለ ({state})፤ ድረ-ገጹ ግን አይመልስም። ብዙ ጊዜ እንደገና ማስነሳት ይበቃል።\nዋጋ፦ ምንም። የጠፋ ነገር አይኖርም።",
          f"The server is there ({state}), but the site does not answer. Often it is enough to start it again.\n"
          "Price: nothing. Nothing is lost by it.")  # fmt: skip
    if v.yes("ሰርቨሩን እንደገና ላስነሳው?", "Shall I start the server again?"):
        what = "reset" if state == "RUNNING" else "start"
        v.must(
            f"{what} the server",
            "compute",
            "instances",
            what,
            SERVER,
            f"--zone={ZONE}",
            timeout=900,
        )
        v.hint = ("ድረ-ገጹ እስኪነሳ እጠብቃለሁ።", "I wait for the site to come up.")
        for _ in range(20):
            v.wait(15)
            again = _machine(v, SERVER)
            ways = _ways(again) if again else []
            number = str(ways[0]["natIP"]) if ways else number
            if _site(v, number):
                v.say("ድረ-ገጹ እንደገና ይሠራል። ምንም አልጠፋም። ለአርክቴክትዎ ይንገሩ።",
                      "The site works again. Nothing is lost. Tell your architect.")  # fmt: skip
                raise Leave
        v.hint = ("", "")
        v.say("ድረ-ገጹ አሁንም አይመልስም።", "The site still does not answer.")
    return machine, number


def _the_number(v: Visit) -> str:
    """The number that was made ours for good and that nobody has now; else that of the first day."""
    ours = v.must_json("look for the number", "compute", "addresses", "list", "--filter=status=RESERVED")  # fmt: skip
    free = [str(one["address"]) for one in ours or [] if str(one.get("name", "")).startswith(visit.ADDRESS_NAME)]  # fmt: skip
    return NUMBER if NUMBER in free or not free else free[0]


# -- the key ---------------------------------------------------------------------------------


def the_key(v: Visit) -> tuple[str, list[str]]:
    """From Secret Manager, or from the paper; and with whose signature the backups are ours."""
    v.say("ምትኬዎቹን የሚከፍተው ቁልፍ ያስፈልጋል። መጀመሪያ በSecret Manager እፈልገዋለሁ።",
          "It needs the key that opens the backups. I look in Secret Manager first.")  # fmt: skip
    v.switch_on("secretmanager.googleapis.com")
    there = visit._secrets_there(v)
    signers = [
        visit._read(v, name, version)
        for name in there if name.startswith("markx-signer-public-")
        for version in visit._versions(v, name)[:1]
    ]  # fmt: skip
    if not signers:
        v.say("የፊርማው መስመር በSecret Manager የለም። `MARKX-BACKUP-SIGNER-1` ብሎ የሚጀምረውን መስመር ይለጥፉ።",
              "The line of the signature is not in Secret Manager. Paste the line that begins with "
              "MARKX-BACKUP-SIGNER-1.")  # fmt: skip
        typed = v.read()
        if not re.fullmatch(r"MARKX-BACKUP-SIGNER-1:[A-Za-z0-9+/=]{40,60}", typed):
            raise Trouble("no_signer")
        signers = [typed]
    names = sorted(name for name in there if name.startswith("markx-recovery-"))
    versions = visit._versions(v, names[-1]) if names else []
    if versions:
        v.say("ቁልፉ በSecret Manager አለ።", "The key is in Secret Manager.")
        return visit._read_copy(v, names[-1], versions[0]), signers
    v.say("ቁልፉ እዚያ የለም። ወረቀቱን ይውሰዱ፦ 17 ቡድኖች፣ እያንዳንዳቸው 4 ምልክቶች። አይታዩም።",
          "The key is not there. Take your paper: 17 groups of 4 signs. They are not shown.")  # fmt: skip
    groups: list[str] = []
    while len(groups) < 17:
        v.say(f"ቡድን {len(groups) + 1}", f"Type group {len(groups) + 1}")
        typed = re.sub(r"\s", "", v.read(hidden=True)).upper()
        if typed == "X":
            raise Leave
        if typed == "B" and groups:
            groups.pop()
        elif re.fullmatch(r"[0-9A-F]{4}", typed):
            groups.append(typed)
        else:
            v.say("4 ምልክቶች፦ 0-9 እና A-F። ወደ ኋላ፦ b", "4 signs: 0-9 and A-F. Back: b")
    if groups.pop() != visit.check_group(groups):
        raise Trouble("the_paper_is_wrong")
    key = visit.groups_to_key(groups)
    v.keep_secret(key, key.removeprefix(visit.KEY_LABEL))
    return key, signers


# -- 2. the old server is put away --------------------------------------------------------------


def put_away(v: Visit, machine: dict[str, Any]) -> None:
    ways = _ways(machine)
    lost = _lost_name(len(_lost_ones(v)))
    v.say(f"የድሮው ሰርቨር ይቆማል፣ {lost} ይባላል፣ ቁጥሩንም ለአዲሱ ይለቃል። አይሰረዝም።\n"
          "ዋጋ፦ የቆመ ሰርቨር ራሱ አያስከፍልም፤ ዲስኩ ግን እንደ ዛሬው ይከፈልበታል፣ በኋላ እስኪሰርዙት ድረስ።",
          f"The old server is stopped, is called {lost}, and gives its number to the new one. It is not deleted.\n"
          "Price: a stopped server costs nothing by itself; its disk goes on costing what it costs today, until you "
          "delete it later.")  # fmt: skip
    if not v.yes("ይህን ላድርገው?", "Shall I do this?"):
        raise Leave
    zone = f"--zone={ZONE}"

    # Each looks first how it stands: a call may have been refused, or its answer lost.
    def the_new_one_is_there() -> bool:
        """Then the old one stays away: the number is the new one's."""
        if not _unfinished(_machine(v, SERVER)):
            return False
        v.stays = STAYS
        return True

    def runs_again() -> None:
        there = None if the_new_one_is_there() else _machine(v, SERVER)
        if there is not None and there.get("status") == "TERMINATED":
            v.must(
                "start the old server again",
                "compute",
                "instances",
                "start",
                SERVER,
                zone,
                timeout=900,
            )

    def named_again() -> None:
        if _machine(v, SERVER) is None:
            v.must(
                "give it its name again",
                "compute",
                "instances",
                "set-name",
                lost,
                f"--new-name={SERVER}",
                zone,
                timeout=900,
            )

    def numbered_again(name: str, number: str) -> None:
        there = None if the_new_one_is_there() else _machine(v, lost)
        if there is not None and number not in [way.get("natIP") for way in _ways(there)]:
            v.must("give it its number again", "compute", "instances", "add-access-config", lost,
                   f"--access-config-name={name}", f"--address={number}", zone, timeout=900)  # fmt: skip

    if machine.get("status") != "TERMINATED":
        v.remember("the old server runs again", runs_again)
        v.must("stop the old server", "compute", "instances", "stop", SERVER, zone, timeout=900)
    v.remember("its name", named_again)
    v.must(
        "give it another name",
        "compute",
        "instances",
        "set-name",
        SERVER,
        f"--new-name={lost}",
        zone,
        timeout=900,
    )
    for way in ways:
        name, number = str(way.get("name") or "external-nat"), str(way["natIP"])
        v.remember("its number", lambda name=name, number=number: numbered_again(name, number))  # type: ignore[misc]
        _take_its_number(v, lost, way)


# -- 3. the new one -------------------------------------------------------------------------------


def make_new(v: Visit, old: dict[str, Any] | None, number: str) -> str:
    """A server as the old one was, at the same number. Gives the number it has."""
    kind = _last(old.get("machineType")) if old else MACHINE
    disk = next(
        (
            int(d["diskSizeGb"])
            for d in (old or {}).get("disks") or []
            if d.get("boot") and d.get("diskSizeGb")
        ),
        DISK_GB,
    )
    tags = ((old or {}).get("tags") or {}).get("items") or ["http-server", "https-server"]
    account = next((str(a["email"]) for a in (old or {}).get("serviceAccounts") or [] if a.get("email")),
                   f"{visit.PROJECT_NUMBER}-compute@developer.gserviceaccount.com")  # fmt: skip
    ours = v.must_json(
        "look for the number", "compute", "addresses", "list", f"--filter=address={number}"
    )
    kept = any(one.get("address") == number for one in ours or [])
    month = A_MONTH.get(kind)
    price = f"{month:.2f}" if month else "UNKNOWN"
    v.say(f"አዲስ ሰርቨር እሠራለሁ፦ {kind}፣ {disk} GB ዲስክ።\nዋጋ፦ ሰርቨሩ በወር {price} ዶላር፣ ዲስኩ በወር {disk * DISK_A_GB:.2f} ዶላር፣ "
          "ቁጥሩ በወር 3.65 ዶላር፦ ለድሮው እንደከፈሉት ሁሉ።",
          f"I make a new server: {kind}, with a disk of {disk} GB.\nPrice: the server {price} US dollars a month, its disk "
          f"{disk * DISK_A_GB:.2f}, its number 3.65: what you paid for the old one.\n({MACHINE_PRICES}, read on {PRICES_READ})")  # fmt: skip
    if not kept:
        v.say(f"ማሳሰቢያ፦ ቁጥሩ {number} ለዘለቄታው የእርስዎ አልነበረም፤ ጎግል ሌላ ቁጥር ይሰጣል። ድረ-ገጹ በአዲስ አድራሻ ይነሳል፤ የራሱ ስም ካለው "
              "ከዚህ በኋላ በጎግል ጉብኝት እርምጃ 6ን እንደገና ያድርጉ።",
              f"Note: the number {number} was not yours for good, so Google gives another one. The site comes up at a new "
              "address; if it has a name of its own, do step 6 of the visit to Google Cloud once more after this.")  # fmt: skip
    if not v.yes("አዲሱን ሰርቨር ልሥራው?", "Shall I make the new server?"):
        raise Leave
    words = [
        "compute", "instances", "create", SERVER, f"--zone={ZONE}", f"--machine-type={kind}",
        "--image-family=ubuntu-2404-lts-amd64", "--image-project=ubuntu-os-cloud",
        f"--boot-disk-size={disk}GB", "--boot-disk-type=pd-balanced", f"--service-account={account}",
        "--scopes=cloud-platform", f"--tags={','.join(tags)}", "--labels=markx=rescue",
    ]  # fmt: skip
    if kept:
        words.append(f"--address={number}")
    v.at = "make the new server"
    made = v.gcloud(*words, timeout=900)
    new = _machine(v, SERVER)  # an answer may be lost on the way: only Google's list says it
    if new is None:
        v.at = "make the new server"
        raise Trouble("google_refused", made.why())
    v.undo.clear()  # the old one stays away from now on
    v.stays = STAYS
    ways = _ways(new)
    if not ways:
        raise Trouble("the_new_server_has_no_number")
    return str(ways[0]["natIP"])


# -- 4. everything back ---------------------------------------------------------------------------


def bring_back(v: Visit, key: str, signers: list[str]) -> None:
    given = json.dumps({"key": key, "signers": signers, "bucket": visit.BACKUPS, "prefix": "markx/production", "at": "last"})  # fmt: skip
    script = visit._setting("RESCUE", ON_THE_SERVER.replace("REPOSITORY", visit.REPOSITORY))
    (v.work / "ssh").mkdir(mode=0o700, exist_ok=True)
    words = [
        "gcloud", "compute", "ssh", f"ubuntu@{SERVER}", f"--zone={ZONE}", "--quiet",
        f"--ssh-key-file={v.work / 'ssh' / 'key'}", f"--project={visit.PROJECT}",
        f"--command=sudo -n bash -c {shlex.quote(script)}",
    ]  # fmt: skip
    v.say("አሁን በአዲሱ ሰርቨር ላይ ሁሉንም እመልሳለሁ፦ አዲሱን ስሪት፣ ቅንብሮቹን፣ የውሂብ ጎታውን እስከ መጨረሻዎቹ ደቂቃዎች። 15 ደቂቃ ያህል ሊወስድ ይችላል። "
          "ስልኩ ቢቋረጥም ሥራው ይቀጥላል፤ ያንኑ መስመር እንደገና ይለጥፉ።",
          "Now everything comes back on the new server: the newest version, the settings, the database up to the last "
          "minutes. It may take about 15 minutes. If your phone loses the connection the work goes on: paste the same "
          "line again.")  # fmt: skip
    ended = ""
    for attempt in range(12):
        v.at = "bring everything back"
        process = subprocess.Popen(
            words, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            errors="replace", env={**os.environ, "CLOUDSDK_CORE_DISABLE_PROMPTS": "1"},
        )  # fmt: skip
        assert process.stdin is not None
        assert process.stdout is not None
        assert process.stderr is not None
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(given)
            process.stdin.close()
        spoke = False
        for line in process.stdout:
            text = line.rstrip()
            if text.startswith(("==", "   ", "RESCUE", "launch: STOPPED", "ማስጀመሪያ፦ ቆሟል")):
                v.line(text)
                spoke = True
            if text.startswith("RESCUE ENDED WITH"):
                ended = text.rsplit(" ", 1)[-1]
        why = process.stderr.read()
        process.wait(60)
        if ended or spoke:
            break
        # A new server takes some minutes until it lets anybody in.
        if attempt == 11:
            raise Trouble("server_not_reached", visit.Done(255, "", why).why())
        v.wait(20)
    if ended != "0":
        raise Trouble("not_everything_came_back", f"ended with {ended or 'no word'}")


def begin(v: Visit) -> None:
    v.say(f"ይህ ለ{BRAND_AM} «ሰርቨሩ ጠፍቷል» የሚል መንገድ ነው። ከእያንዳንዱ እርምጃ በፊት ዋጋውን እናገራለሁ፣ እጠይቅዎታለሁም። ሥዕሎችና ሰነዶች በጎግል ማከማቻ ናቸው፤ አልጠፉም።",
          f"This is the way back for {BRAND} when its machine is gone. Before each step I say what it costs, and "
          "ask you. The pictures and papers are in Google's own stores and were never gone.")  # fmt: skip
    visit.look_who_is_here(v)


def rescue(v: Visit) -> None:
    v.step = "look"
    begin(v)
    machine, number = look(v)
    v.step = "key"
    key, signers = the_key(v)
    while True:
        if not _unfinished(machine):
            if machine is not None and machine.get("name") == SERVER:
                v.step = "away"
                # As it stands now: it may have been started since it was looked at.
                machine = _machine(v, SERVER) or machine
                put_away(v, machine)
            elif machine is not None:
                for way in _ways(machine):  # closed before its number was taken
                    _take_its_number(v, str(machine["name"]), way)
            v.step = "new"
            number = make_new(v, machine, number)
        v.step = "back"
        try:
            bring_back(v, key, signers)
            break
        except Trouble as trouble:
            if trouble.code != "server_not_reached":
                raise
            v.say("አዲሱ ሰርቨር ማንንም አያስገባም። ይህንንም አንስቼ ሌላ መሥራት እችላለሁ፤ ከመሥራቴ በፊት ዋጋውን እንደገና እናገራለሁ።",
                  "The new server lets nobody in. I can put it away as well and make another one; before that I say "
                  "the price again.")  # fmt: skip
            if not v.yes("ሌላ አዲስ ሰርቨር ልሥራ?", "Shall I make another new server?"):
                raise
            _finished(v)
            v.stays = None
            machine = _machine(v, SERVER)
    v.step = "answer"
    for _ in range(20):
        if _site(v, number):
            break
        v.wait(15)
    else:
        raise Trouble("the_site_does_not_answer")
    v.proven = True
    _finished(v)
    v.say("ድረ-ገጹ እንደገና ይመልሳል። የመጨረሻው ትዕዛዝ የትኛው እንደሆነ ከላይ ተጽፏል፤ ከዚያ በኋላ ያዘዘ ሰው ካለ ደውለው ይጠይቁ።\n"
          f"የድሮው ሰርቨር ካለ {LOST} ይባላል፦ ሁሉም በሳምንት ውስጥ ትክክል ከሆነ በጎግል ገጽ ላይ ሊሰርዙት ይችላሉ።",
          "The site answers again. Which order is the last one that is there stands above; whoever ordered after "
          f"that, call them.\nThe old server, if there is one, is called {LOST}: when everything has been right for a "
          "week you can delete it on Google's page.")  # fmt: skip


def main() -> int:
    os.umask(0o077)
    v = Visit()
    for name in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(name, visit._the_phone_is_gone)
    code = 0
    try:
        rescue(v)
    except (Leave, KeyboardInterrupt):
        code = 1 if v.put_back() else 0
        v.line()
    except Trouble as trouble:
        visit._failed(v, trouble, 0)
        code = 1
    finally:
        visit.tidy(v)
    return code


if __name__ == "__main__":
    sys.exit(main())
