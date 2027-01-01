"""Makes everything that follows from the name and the sign (D-196; brand/README.md).

    uv run python ../../brand/make.py                      (in apps/api) writes it
    uv run python ../../brand/make.py --check              says what is out of date
    uv run python ../../brand/make.py name --latin "Two Words" --amharic "ሁለት ቃላት" --short TW

It draws with Pillow, so it needs no browser and no program of its own, and the same name gives
the same pictures wherever it runs.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = HERE / "name.json"
SIGN = HERE / "sign.svg"
ANDROID = ROOT / "apps" / "android"
STORE = ROOT / "docs" / "google-play"
API, WEB = ROOT / "apps" / "api", ROOT / "apps" / "web"
FONTS = WEB / "assets" / "fonts"
LATIN_FONT = FONTS / "noto-sans-ethiopic-latin-700-normal.woff"

# The site's own colours (D-113): `apps/web/src/lib/theme.ts`.
GREEN, DARK_GREEN, WHITE = (17, 105, 78), (11, 79, 58), (255, 255, 255)
SHORTEST, LONGEST = 2, 14
SMOOTH = 8  # everything is drawn so many times larger, and then made smaller


class NotAName(ValueError):
    """What was given cannot be the name; the words say why."""


# -- the name ---------------------------------------------------------------------------


def looked_at(name: dict[str, Any]) -> dict[str, Any]:
    """The name, or `NotAName` with the reason."""
    keys = {"latin", "amharic", "file", "short", "article", "common", "first", "earlier"}
    if set(name) != keys:
        raise NotAName(f"name.json must have exactly these: {', '.join(sorted(keys))}")
    latin, amharic = name["latin"], name["amharic"]
    if not re.fullmatch(r"[A-Za-z]+( [A-Za-z]+)?", latin):
        raise NotAName(
            "latin: Latin letters without numbers, one word or two with one space between them"
        )
    if not SHORTEST <= len(latin) <= LONGEST:
        raise NotAName(f"latin: {SHORTEST} to {LONGEST} signs, so that it fits into the header")
    if not re.fullmatch(r"[\u1200-\u135a]+( [\u1200-\u135a]+)?", amharic) or len(amharic) > LONGEST:
        raise NotAName(f"amharic: Amharic letters, one word or two, at most {LONGEST} signs")
    if name["file"] != re.sub(r"[^a-z0-9]", "", latin.lower()):
        raise NotAName("file: the Latin name in small letters without a space")
    if not re.fullmatch(r"[A-Z]{2}", name["short"]):
        raise NotAName("short: two capital letters")
    if name["article"] not in ("a", "an"):
        raise NotAName('article: "a" or "an"')
    for one in name["earlier"]:
        if set(one) != {"latin", "amharic", "short", "article", "common"}:
            raise NotAName("earlier: each with latin, amharic, short, article and common")
    for one in (name, *name["earlier"]):
        if not set(one["common"]) <= {"latin", "amharic"}:
            raise NotAName('common: nothing, "latin" or "amharic"')
    if set(name["first"]) != {"latin", "amharic", "short", "article"}:
        raise NotAName("first: the first name of all, which never changes")
    if _who(name) in [_who(one) for one in name["earlier"]]:
        raise NotAName("this name is one of the earlier ones too")
    return name


def article_of(latin: str) -> str:
    """By its first letter. "a unicorn" and "an hour" are said otherwise: then give it by hand."""
    return "an" if latin[0].lower() in "aeiou" else "a"


def _who(name: dict[str, Any]) -> tuple[str, str, str]:
    return name["latin"], name["amharic"], name["short"]


def _texts() -> Iterator[str]:
    """What people read, before the name is filled in: the messages, and the texts in the programs."""
    yield from (
        (WEB / "messages" / f"{one}.json").read_text(encoding="utf-8") for one in ("en", "am")
    )
    yield (API / "markx" / "amharic" / "texts.json").read_text(encoding="utf-8")
    for file in sorted((API / "markx" / "rules" / "drafts").glob("*.md")):
        yield file.read_text(encoding="utf-8")
    for file in sorted((API / "markx").rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        said = {id(one.value) for one in ast.walk(tree) if isinstance(one, ast.Expr)}  # docstrings
        yield from (
            one.value for one in ast.walk(tree)
            if isinstance(one, ast.Constant) and isinstance(one.value, str) and id(one) not in said
        )  # fmt: skip


def common_words(latin: str, amharic: str) -> dict[str, int]:
    """Which of the two is also an ordinary word, which texts have without meaning the name (or stands
    inside such words, in Amharic): then nobody can tell from a text alone which of them is meant."""
    looks = {
        "latin": re.compile(rf"(?<![A-Za-z]){re.escape(latin)}(?![a-z])"),
        "amharic": re.compile(re.escape(amharic)),
    }
    counts = dict.fromkeys(looks, 0)
    for text in _texts():
        for which, look in looks.items():
            counts[which] += len(look.findall(text))
    return {which: count for which, count in counts.items() if count}


def renamed(now: dict[str, Any], latin: str, amharic: str, short: str, article: str | None) -> dict[str, Any]:  # fmt: skip
    """The new name, with the one before among the earlier ones: also when only its Amharic or its
    short form is corrected, for that was in use too. A name that comes back is the name again and no
    longer an earlier one."""
    latin, amharic = " ".join(latin.split()), " ".join(amharic.split())
    earlier = [
        {key: now[key] for key in ("latin", "amharic", "short", "article", "common")},
        *now["earlier"],
    ]
    new = {"latin": latin, "amharic": amharic, "short": short.upper()}
    known = next(
        (one["common"] for one in earlier if (one["latin"], one["amharic"]) == (latin, amharic)),
        None,
    )
    return looked_at({
        "latin": latin, "amharic": amharic, "file": re.sub(r"[^a-z0-9]", "", latin.lower()),
        "short": short.upper(), "article": article or article_of(latin),
        "common": list(common_words(latin, amharic)) if known is None else known,
        "first": now["first"],
        "earlier": [one for one in earlier if _who(one) != _who(new)],
    })  # fmt: skip


def _as_json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


# -- the sign ---------------------------------------------------------------------------


def paths_of_the_sign(svg: str) -> list[dict[str, Any]]:
    """What is drawn, from `sign.svg`: a square of 24, paths alone, each a line or a filled shape."""
    root = ET.fromstring(svg)  # noqa: S314 (our own file)
    if root.get("viewBox") != "0 0 24 24":
        raise NotAName("sign.svg: its viewBox must be 0 0 24 24")
    out: list[dict[str, Any]] = []
    for one in root:
        if not one.tag.endswith("}path"):
            raise NotAName("sign.svg: only paths")
        line = one.get("stroke") == "currentColor"
        if line == (one.get("fill") == "currentColor"):
            raise NotAName(
                "sign.svg: each path has currentColor either as its stroke or as its fill"
            )
        out.append(
            {"d": one.attrib["d"], "width": float(one.get("stroke-width", "1")) if line else 0}
        )
    return out


def _points(d: str) -> list[list[tuple[float, float]]]:
    """A path as lines from point to point: M, L, H, V, C and Z, absolute or relative."""
    parts = re.findall(r"[MmLlHhVvCcZz]|-?\d*\.?\d+", d)
    out: list[list[tuple[float, float]]] = []
    x = y = 0.0
    command, at = "", 0

    def number() -> float:
        nonlocal at
        at += 1
        return float(parts[at - 1])

    while at < len(parts):
        if parts[at].isalpha():
            command = parts[at]
            at += 1
            if command in "Zz":
                out[-1].append(out[-1][0])
                x, y = out[-1][0]
                continue
        near = command.islower()
        if command in "Mm":
            x, y = (x if near else 0) + number(), (y if near else 0) + number()
            out.append([(x, y)])
            command = "l" if near else "L"
            continue
        if command in "Cc":
            ends = [
                ((x if near else 0) + number(), (y if near else 0) + number()) for _ in range(3)
            ]
            for step in range(1, 25):
                t = step / 24
                w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3)
                out[-1].append(tuple(  # type: ignore[arg-type]
                    sum(a * p[i] for a, p in zip(w, ((x, y), *ends), strict=True)) for i in (0, 1)
                ))  # fmt: skip
            x, y = ends[-1]
            continue
        if command in "Hh":
            x = (x if near else 0) + number()
        elif command in "Vv":
            y = (y if near else 0) + number()
        else:
            x, y = (x if near else 0) + number(), (y if near else 0) + number()
        out[-1].append((x, y))
    return out


def draw_sign(draw: ImageDraw.ImageDraw, sign: list[dict[str, Any]], at: tuple[float, float], size: float, colour: tuple[int, int, int]) -> None:  # fmt: skip
    """The sign, `size` wide and high, with its corner at `at`."""
    scale = size / 24
    for path in sign:
        for line in _points(path["d"]):
            points = [(at[0] + px * scale, at[1] + py * scale) for px, py in line]
            if not path["width"]:
                draw.polygon(points, fill=colour)
                continue
            wide = path["width"] * scale
            draw.line(points, fill=colour, width=round(wide))
            for px, py in points:  # round ends and round corners
                draw.ellipse(
                    (px - wide / 2, py - wide / 2, px + wide / 2, py + wide / 2), fill=colour
                )


# -- the pictures -----------------------------------------------------------------------


def icon(sign: list[dict[str, Any]], size: int, *, corners: bool = True, of_it: float = 0.84) -> Image.Image:  # fmt: skip
    """The sign in white on the green square. `of_it`: how much of the square the sign takes."""
    big = size * SMOOTH
    square = Image.new("RGB", (big, big), GREEN)
    inside = big * of_it
    draw_sign(ImageDraw.Draw(square), sign, ((big - inside) / 2,) * 2, inside, WHITE)
    square = square.resize((size, size), Image.Resampling.LANCZOS)
    if not corners:
        return square
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), big * 14 / 64, fill=255)
    out = square.convert("RGBA")
    out.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return out


def badge(sign: list[dict[str, Any]], size: int) -> Image.Image:
    """The sign alone, white on nothing: what a phone shows at its upper edge while there is news
    (D-203). It takes the shape and gives it a colour of its own."""
    big = size * SMOOTH
    drawn = Image.new("RGB", (big, big), (0, 0, 0))
    draw_sign(ImageDraw.Draw(drawn), sign, (0, 0), big, WHITE)
    out = Image.new("RGBA", (size, size), (*WHITE, 0))
    out.putalpha(drawn.convert("L").resize((size, size), Image.Resampling.LANCZOS))
    return out


def front(sign: list[dict[str, Any]], size: int) -> Image.Image:
    """The sign alone, white on nothing, in the middle: Android lays it on the green and cuts its own
    shape out of both (D-204)."""
    inside = badge(sign, size // 2)
    out = Image.new("RGBA", (size, size), (*WHITE, 0))
    out.paste(inside, ((size - inside.width) // 2,) * 2)
    return out


def card(
    sign: list[dict[str, Any]], latin: str, wide_high: tuple[int, int] = (1200, 630)
) -> Image.Image:
    """What a chat shows for a link without a photo of its own, 1200 × 630 (D-141); and the large
    picture in the store of Google Play (D-204)."""
    wide, high = wide_high[0] * 2, wide_high[1] * 2
    out = Image.new("RGB", (wide, high), DARK_GREEN)
    draw = ImageDraw.Draw(out)
    draw.rectangle((0, high - 24 * 2, wide, high), fill=GREEN)
    size = 180 * 2
    while True:
        font = ImageFont.truetype(LATIN_FONT, size)
        mark, gap = size * 1.05, size * 0.12
        left, _, right, _ = draw.textbbox((0, 0), latin, font=font, anchor="ls")
        whole = mark + gap + right - left
        if whole <= wide - 2 * 200:
            break
        size -= 4
    x, base = (wide - whole) / 2, high / 2 + size * 0.3
    draw_sign(draw, sign, (x, base - size * 0.36 - mark / 2), mark, WHITE)
    draw.text((x + mark + gap - left, base), latin, font=font, fill=WHITE, anchor="ls")
    return out.resize(wide_high, Image.Resampling.LANCZOS)


def _png(image: Image.Image) -> bytes:
    """With at most 64 colours, which is all that two greens and white need for their edges."""
    out = io.BytesIO()
    image.quantize(64, method=Image.Quantize.FASTOCTREE).save(out, "PNG", optimize=True)
    return out.getvalue()


def _every_colour(image: Image.Image) -> bytes:
    """As Google Play asks for it: 24 or 32 bits for each dot, and no list of colours."""
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def _ico(images: list[Image.Image]) -> bytes:
    """A favicon.ico that holds its sizes as PNG."""
    files = [_png(one) for one in images]
    at = 6 + 16 * len(files)
    head, body = struct.pack("<HHH", 0, 1, len(files)), b""
    for image, data in zip(images, files, strict=True):
        side = image.width % 256
        head += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), at + len(body))
        body += data
    return head + body


def _icon_svg(sign: list[dict[str, Any]], latin: str) -> str:
    drawn = "\n".join(
        f'    <path d="{one["d"]}" '
        + (f'fill="none" stroke="#ffffff" stroke-width="{one["width"]:g}"' if one["width"] else 'fill="#ffffff"')
        + "/>"
        for one in sign
    )  # fmt: skip
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="{latin}">\n'
        "  <!-- Made by brand/make.py from brand/sign.svg: the sign in white on the site's green. -->\n"
        '  <rect width="64" height="64" rx="14" fill="#11694e"/>\n'
        '  <g stroke-linecap="round" stroke-linejoin="round" transform="translate(5 5) scale(2.25)">\n'
        f"{drawn}\n  </g>\n</svg>\n"
    )


def _called(name: dict[str, Any]) -> bytes:
    """The name alone, for the few parts of a page that run in the browser: each letter that goes there
    is weighed (the page-weight limit), and the sign and the marks have no use there."""
    return (
        "// Made by brand/make.py from brand/name.json (D-196). Only the name, for what runs in the browser;\n"
        "// everything else takes it from `brand.ts`.\n"
        f"export const BRAND: string = {json.dumps(name['latin'])};\n"
        f"export const BRAND_AM: string = {json.dumps(name['amharic'], ensure_ascii=False)};\n"
        "/** Before the names of files that people download. */\n"
        f"export const FILE: string = {json.dumps(name['file'])};\n"
    ).encode()


# -- everything that follows -------------------------------------------------------------


def _for_android(name: dict[str, Any], sign: list[dict[str, Any]]) -> dict[Path, bytes]:
    """The app's name, colours and icon (D-204)."""
    res = ANDROID / "app" / "src" / "main" / "res"
    head = '<?xml version="1.0" encoding="utf-8"?>\n<!-- Written by brand/make.py. -->\n'

    def called(said: str) -> bytes:
        return f'{head}<resources>\n    <string name="app_name">{said}</string>\n</resources>\n'.encode()

    colour = "#{:02x}{:02x}{:02x}".format
    return {
        res / "values" / "name.xml": called(name["latin"]),
        res / "values-am" / "name.xml": called(name["amharic"]),
        res / "values" / "colours.xml": (
            f'{head}<resources>\n    <color name="brand">{colour(*GREEN)}</color>\n'
            f'    <color name="paper">{colour(*WHITE)}</color>\n</resources>\n'
        ).encode(),
        res / "mipmap-anydpi-v26" / "icon.xml": (
            f'{head}<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '    <background android:drawable="@color/brand" />\n'
            '    <foreground android:drawable="@drawable/icon_front" />\n'
            '    <monochrome android:drawable="@drawable/icon_front" />\n</adaptive-icon>\n'
        ).encode(),
        res / "mipmap-xxxhdpi" / "icon.png": _png(icon(sign, 192)),
        res / "drawable-xxxhdpi" / "icon_front.png": _png(front(sign, 432)),
        res / "drawable-xxxhdpi" / "notice.png": _png(badge(sign, 96)),
        # For the page in the store: Google cuts the corners itself.
        STORE / "icon-512.png": _every_colour(
            icon(sign, 512, corners=False, of_it=0.7).convert("RGBA")
        ),
        STORE / "large-picture.png": _every_colour(card(sign, name["latin"], (1024, 500))),
        STORE / "store-page.md": (HERE / "store-page.md")
        .read_text(encoding="utf-8")
        .replace("[[brand:am]]", name["amharic"])
        .replace("[[brand]]", name["latin"])
        .encode(),
    }


def everything(name: dict[str, Any], svg: str) -> dict[Path, bytes]:
    sign = paths_of_the_sign(svg)
    public = WEB / "public"
    small = [icon(sign, side) for side in (16, 32, 48)]
    # What a visitor's browser gets has no earlier name in it.
    of_the_web = {key: name[key] for key in ("latin", "amharic", "file", "article")}
    # Only the letters with which the numbers of orders begin, today's first.
    shorts = list(dict.fromkeys([name["short"], *(one["short"] for one in name["earlier"])]))
    return {
        API / "markx" / "core" / "name.json": _as_json(name),
        WEB / "src" / "lib" / "name.json": _as_json({**of_the_web, "shorts": shorts, "sign": sign}),
        WEB / "src" / "lib" / "called.ts": _called(name),
        WEB / "src" / "app" / "icon.svg": _icon_svg(sign, name["latin"]).encode(),
        public / "favicon.ico": _ico(small),
        public / "icon-192.png": _png(icon(sign, 192)),
        public / "icon-512.png": _png(icon(sign, 512)),
        # A phone cuts its own shape out of this one, so the sign keeps to the middle.
        public / "icon-maskable-512.png": _png(icon(sign, 512, corners=False, of_it=0.6)),
        public / "icon-badge.png": _png(badge(sign, 96)),
        public / "apple-touch-icon.png": _png(icon(sign, 180, corners=False)),
        public / "card.png": _png(card(sign, name["latin"])),
        **_for_android(name, sign),
    }


def _same(path: Path, made: bytes) -> bool:
    """A picture is the same when nobody could see a difference: another version of Pillow may pack
    it otherwise, or draw an edge a shade lighter."""
    if not path.is_file():
        return False
    there = path.read_bytes()
    if there == made or path.suffix not in (".png", ".ico"):
        return there == made
    one, other = (Image.open(io.BytesIO(data)) for data in (there, made))
    if one.size != other.size:
        return False
    difference = ImageChops.difference(one.convert("RGBA"), other.convert("RGBA"))
    return all(high <= 24 for _, high in difference.getextrema())  # type: ignore[misc]


def guide_fits(name: dict[str, Any]) -> int:
    """The pictures of the guide for shops are taken from the real pages, so the header stands in them.
    No program of this folder can take them: a running site is needed."""
    taken = json.loads((HERE / "guide-pictures.json").read_text(encoding="utf-8"))
    sign = hashlib.sha256(SIGN.read_bytes()).hexdigest()
    if (taken["taken_as"], taken["in_amharic"], taken["sign"]) == (
        name["latin"],
        name["amharic"],
        sign,
    ):
        sys.stdout.write(f"the guide's pictures were taken as {name['latin']}\n")
        return 0
    sys.stdout.write(
        f"the guide's pictures were taken as {taken['taken_as']} ({taken['in_amharic']}), or with another sign: take them again, "
        "docs/runbooks/the-new-name.md, part 2\n"
    )
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="make.py", description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="change nothing; exit 1 when something is out of date"
    )
    parser.add_argument(
        "--check-guide",
        action="store_true",
        help="were the guide's pictures taken with this name and sign?",
    )
    new = parser.add_subparsers(dest="what").add_parser("name", help="give it another name")
    new.add_argument("--latin", required=True)
    new.add_argument("--amharic", required=True)
    new.add_argument("--short", required=True)
    new.add_argument("--article", choices=["a", "an"], help="when it is not said as it is written")
    chosen = parser.parse_args(argv)
    try:
        name = looked_at(json.loads(NAME.read_text(encoding="utf-8")))
        if chosen.what == "name":
            name = renamed(name, chosen.latin, chosen.amharic, chosen.short, chosen.article)
            NAME.write_bytes(_as_json(name))
            for which in name["common"]:
                sys.stdout.write(
                    f"NOTE: {name[which]} is an ordinary word of our texts too. Everything works with it, but no "
                    "check can tell the word from the name any more (docs/runbooks/the-new-name.md, part 1)\n"
                )
        made = everything(name, SIGN.read_text(encoding="utf-8"))
    except NotAName as why:
        sys.stderr.write(f"{why}\n")
        return 2
    if chosen.check_guide:
        return guide_fits(name)
    old = [path for path, data in made.items() if not _same(path, data)]
    for path in old:
        if not chosen.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(made[path])
        sys.stdout.write(f"{'out of date' if chosen.check else 'made'}: {path.relative_to(ROOT)}\n")
    if not old:
        sys.stdout.write(f"{name['latin']}: everything is as it should be\n")
    return 1 if chosen.check and old else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
