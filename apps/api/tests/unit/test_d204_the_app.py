"""D-204: the app for Android, and what the founder pastes into Google Play. All of it is new. That the
app is built and is what it should be is looked at by GitHub (`.github/workflows/app.yml`)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest
from PIL import Image

from markx.core import settings_store

ROOT = Path(__file__).resolve().parents[4]
ANDROID = ROOT / "apps" / "android"
RES = ANDROID / "app" / "src" / "main" / "res"
XML = "{http://schemas.android.com/apk/res/android}"
PRINT = ":".join(f"{n:02X}" for n in range(32))


def _name() -> dict[str, str]:
    return dict(json.loads((ROOT / "brand" / "name.json").read_text(encoding="utf-8")))


def _texts(page: str) -> dict[str, str]:
    return {m[1]: m[2] for m in re.finditer(r"```text (\w\w \w+)\n(.*?)\n```", page, re.S)}


@pytest.mark.parametrize("latin", ["today", "Ovelindasquare"])
def test_every_text_for_the_store_has_room_with_any_name(latin: str) -> None:
    name = _name()
    page = (ROOT / "brand" / "store-page.md").read_text(encoding="utf-8")
    called = name["latin"] if latin == "today" else latin
    amharic = name["amharic"] if latin == "today" else "ኦቨሊንዳስኴር"
    texts = _texts(page.replace("[[brand:am]]", amharic).replace("[[brand]]", called))
    assert sorted(texts) == ["am long", "am name", "am short", "en long", "en name", "en short"]
    for which, text in texts.items():
        most = {"name": 30, "short": 80, "long": 4000}[which[3:]]
        assert 10 < len(text) <= most, f"{which}: {len(text)} signs"
        # Google refuses a page that praises itself or calls people to act.
        assert not re.search(
            r"(?i)\b(best|free|number one|#1|top|cheapest|install now|download now)\b", text
        ), which
        # No digital product is sold in the app, so none is promised.
        assert not re.search(r"(?i)digital|e-?book|licen[cs]e key|ዲጂታል", text), which


def test_the_page_for_the_store_has_the_name_of_today() -> None:
    page = (ROOT / "docs" / "google-play" / "store-page.md").read_text(encoding="utf-8")
    assert _name()["latin"] in page
    assert "[[" not in page


def test_the_pictures_are_as_google_asks_for_them() -> None:
    folder = ROOT / "docs" / "google-play"
    wanted = {"icon-512.png": ((512, 512), {"RGBA"}), "large-picture.png": ((1024, 500), {"RGB"})}
    wanted |= {
        f"{lang}-{n}.png": ((1080, 1920), {"RGB", "RGBA"})
        for lang in ("en", "am")
        for n in range(1, 7)
    }
    for file, (size, modes) in wanted.items():
        with Image.open(folder / file) as picture:
            assert (picture.size, picture.mode in modes) == (size, True), file
        assert (folder / file).stat().st_size <= 1024 * 1024, file


def test_the_app_asks_for_news_and_for_nothing_else() -> None:
    manifest = ElementTree.parse(ANDROID / "app/src/main/AndroidManifest.xml").getroot()  # noqa: S314 (our own file)
    asks = [one.attrib[f"{XML}name"] for one in manifest.iter("uses-permission")]
    assert asks == ["android.permission.POST_NOTIFICATIONS"]
    application = manifest.find("application")
    assert application is not None
    assert application.attrib[f"{XML}allowBackup"] == "false"
    links = [one for one in manifest.iter("intent-filter") if one.get(f"{XML}autoVerify") == "true"]
    assert len(links) == 1
    assert {k: v for data in links[0].iter("data") for k, v in data.attrib.items()} == {
        f"{XML}scheme": "https", f"{XML}host": "${host}",
    }  # fmt: skip
    build = (ANDROID / "app" / "build.gradle").read_text(encoding="utf-8")
    assert int(re.findall(r"targetSdk (\d+)", build)[0]) >= 36


def test_name_and_colours_are_those_of_the_one_place() -> None:
    def said(path: str) -> str:
        return (RES / path).read_text(encoding="utf-8")

    assert f'<string name="app_name">{_name()["latin"]}</string>' in said("values/name.xml")
    assert f'<string name="app_name">{_name()["amharic"]}</string>' in said("values-am/name.xml")
    theme = (ROOT / "apps/web/src/lib/theme.ts").read_text(encoding="utf-8")
    green = re.findall(r'highland: "(#[0-9a-f]{6})"', theme)[0]
    assert f'<color name="brand">{green}</color>' in said("values/colours.xml")


def test_no_key_and_no_address_stands_in_the_apps_folder() -> None:
    """The address has one place on GitHub, and the founder's key has none."""
    site = re.findall(
        r"^  MARKX_SITE: https://(\S+)$",
        (ROOT / ".github/workflows/outside-check.yml").read_text(encoding="utf-8"), re.M,
    )  # fmt: skip
    assert len(site) == 1
    for path in [*ANDROID.rglob("*"), ROOT / ".github/workflows/app.yml"]:
        if path.is_file() and path.suffix not in {".png"} and "/build/" not in str(path):
            assert site[0] not in path.read_text(encoding="utf-8"), path
            assert path.suffix not in {".jks", ".keystore", ".p12"}
    workflow = (ROOT / ".github/workflows/app.yml").read_text(encoding="utf-8")
    assert "secrets." not in workflow  # nothing of the founder's is given to it
    assert "contents: read" in workflow
    assert "write" not in re.sub(r"#.*", "", workflow)
    sign = (ROOT / "infra/google-play/sign.sh").read_text(encoding="utf-8")
    assert not re.search(r"\b(curl|wget|gcloud|gsutil|scp|nc)\b", re.sub(r"#.*", "", sign))


@pytest.mark.parametrize(
    "said",
    [
        "com.example.app", f"com.example.app {PRINT[:-3]}", f"Com.Example {PRINT}", f"app {PRINT}",
        f"com.example.app {PRINT} {PRINT}", f"com.example.app {PRINT}\nsomething else",
    ],
)  # fmt: skip
def test_a_line_that_is_no_app_is_refused(said: str) -> None:
    assert settings_store.own_apps(said) is None


def test_the_same_app_may_have_two_keys() -> None:
    """The one of a trial or an upload, and the one with which Google hands it out."""
    other = PRINT.replace("00:", "FF:")
    said = (
        f"com.example.app {PRINT.lower()}\n\n  com.example.app {other}\ntrial.example.app {PRINT}\n"
    )
    assert settings_store.own_apps(said) == {
        "com.example.app": [PRINT, other], "trial.example.app": [PRINT],
    }  # fmt: skip
    assert settings_store.own_apps("") == {}
