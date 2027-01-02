"""How the server looks: each person's theme, or colours and a logo that whoever runs it chose for everyone."""

import io
import re
import uuid
from functools import lru_cache

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

from hoardstuff import packages, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.colors import BLACK, INK, PAPER, READABLE, contrast, mix, stand_out, text_on
from hoardstuff.inventory.wording import of_package

MODES = ("light", "dark")
PARTS = ("bar", "buttons", "background")
SITE = "site"  # stands beside the themes in User.Theme when the server has its own colours
MAX_LOGO = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
LARGEST = (800, 256)
KINDS = ("", "-icon", "-touch", "-app")  # as it is, for the browser's tab, and for the home screens of phones


class BadLook(ValueError):
    """Says what is wrong, for the person who chose it."""


# ---- colours


def check_color(value: str, mode: str, part: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", value):
        raise BadLook(_("A colour looks like #1f1428."))
    # Between the two, neither dark nor light words would read well.
    if part == "background" and contrast(value, BLACK if mode == "light" else PAPER) < 10:
        if mode == "light":
            raise BadLook(_("That background is too dark for the light version."))
        raise BadLook(_("That background is too light for the dark version."))
    return value


def _shades(mode: str, bar: str, buttons: str, background: str) -> dict[str, str]:
    """Every colour a page uses, worked out from three so that words can always be read."""
    ink = (INK, BLACK) if mode == "light" else ("#f4eff7", PAPER)
    ink = ink[0] if contrast(ink[0], background) >= 7 else ink[1]
    panel = mix(background, ink, 0.06)
    grounds = [background, panel]
    chart = stand_out(buttons, ink, grounds, 3.2)
    bad = stand_out("#b3261e" if mode == "light" else "#ff9b8f", ink, grounds, READABLE)
    on_bar = text_on(bar)
    # A deeper shade of the buttons, so that they and the marks still show on it. Black has none deeper.
    show = stand_out(buttons, BLACK if contrast(buttons, BLACK) >= 3 else PAPER, [buttons], 3)
    return {
        "bg": background, "panel": panel, "ink": ink, "line": mix(background, ink, 0.2),
        "soft": stand_out(mix(background, ink, 0.65), ink, grounds, READABLE),
        "field": stand_out(mix(background, ink, 0.45), ink, grounds, 3.2),
        "accent": buttons, "on-accent": text_on(buttons), "bad": bad, "on-bad": text_on(bad),
        "bar": bar, "on-bar": on_bar, "bar-mark": buttons if contrast(buttons, bar) >= 3 else on_bar,
        "chart": chart, "chart-hot": ink,
        "show": show, "show-board": mix(show, BLACK, 0.3), "on-show": text_on(show),
    }  # fmt: skip


def _behind_logo(colors: list[str]) -> str:
    """The server's logo was made for its bar, so where the bar is another colour it brings its own ground."""
    return f"--logo-ground:light-dark({colors[0]},{colors[3]});--logo-edge:5px"


@lru_cache(maxsize=8)
def _style(colors: tuple[str, ...]) -> str:
    light, dark = (_shades(mode, *colors[i : i + 3]) for i, mode in ((0, "light"), (3, "dark")))
    return ";".join(f"--{name}:light-dark({light[name]},{dark[name]})" for name in light)


def _colors(values: dict[str, str]) -> list[str]:
    """The six that were chosen. One that can't be used, which only a variable in the container can set, gives
    way to HoardStuff's own."""
    colors = []
    for mode in MODES:
        for part in PARTS:
            key = f"{mode}_{part}"
            try:
                colors.append(check_color(values[key], mode, part))
            except BadLook:
                colors.append(siteconfig.OPTIONS[key].default)
    return colors


def bar_color(values: dict[str, str]) -> str:
    """The dark top bar's, for the edge around the app on a phone."""
    own = siteconfig.on(values["site_colors"])
    return _colors(values)[len(PARTS) + PARTS.index("bar")] if own else siteconfig.OPTIONS["dark_bar"].default


def style(values: dict[str, str]) -> str:
    """The server's colours, for a style attribute."""
    return _style(tuple(_colors(values)))


# ---- the logo


def _path(name: str) -> str:
    return f"site/{name}.png"


def _png(picture: Image.Image) -> ContentFile:
    out = io.BytesIO()
    picture.save(out, "PNG")
    return ContentFile(out.getvalue())


def read_logo(file) -> Image.Image:
    if file.size > MAX_LOGO:
        raise BadLook(_("That picture is larger than 5 MB."))
    try:
        with Image.open(file, formats=["PNG", "WEBP", "JPEG", "GIF"]) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise BadLook(_("That picture has too many pixels. 512 by 512 is plenty."))
            picture = ImageOps.exif_transpose(opened).convert("RGBA")
    except BadLook:
        raise
    except Exception as exc:  # each format's reader has errors of its own for a file that is damaged
        raise BadLook(_("That file isn't a picture HoardStuff can use. Choose a PNG, WebP or JPEG.")) from exc
    picture.thumbnail(LARGEST)
    return picture


def save_logo(mode: str, picture: Image.Image | None) -> None:
    """Keeps the logo for light or dark pages, or with None goes back to the other one, or HoardStuff's."""
    old = siteconfig.get(f"{mode}_logo")
    name = ""
    if picture:
        name = uuid.uuid4().hex
        square = ImageOps.pad(picture, (180, 180), color=(0, 0, 0, 0))
        ground = Image.new("RGBA", square.size, PAPER if mode == "light" else INK)
        # A phone fills what is see-through with black.
        touch = Image.alpha_composite(ground, square).convert("RGB")
        # Android cuts this one into its own shape, and promises to leave the middle four fifths.
        app = ground.resize((512, 512))
        middle = ImageOps.pad(picture, (360, 360), color=(0, 0, 0, 0))
        app.alpha_composite(middle, (76, 76))
        for kind, made in zip(KINDS, (picture, square, touch, app.convert("RGB")), strict=True):
            default_storage.save(_path(name + kind), _png(made))
    siteconfig.save(f"{mode}_logo", name)
    if old:
        for kind in KINDS:
            default_storage.delete(_path(old + kind))


def open_logo(name: str):
    """The file of a logo that is in use, or None."""
    names = {siteconfig.get(f"{mode}_logo") for mode in MODES} - {""}
    if name not in {one + kind for one in names for kind in KINDS}:
        return None
    try:
        return default_storage.open(_path(name))
    except FileNotFoundError:
        return None


def _logos(values: dict[str, str]) -> dict[str, str] | None:
    """Where each logo is, without the ending. One stands in for the other."""
    light, dark = (values[f"{mode}_logo"] for mode in MODES)
    if not light and not dark:
        return None
    start = reverse("logo", args=["x"]).removesuffix("x.png")
    return {"light": start + (light or dark), "dark": start + (dark or light)}


# ---- what a page shows


def theme_choices(values: dict[str, str]) -> list[tuple[str, str]]:
    """With the server's own colours there is no picking a theme. High contrast stays, for people who can't
    read those colours; to take that away too, leave it out here and in *look*."""
    if siteconfig.on(values["site_colors"]):
        return [(SITE, _("This server's colours")), (User.Theme.CONTRAST.value, User.Theme.CONTRAST.label)]
    first, last = User.Theme.choices
    return [first, *((key, of_package(theme, theme.spec["name"])) for key, theme in packages.THEMES.items()), last]


def samples(values: dict[str, str]) -> list[tuple[str, str, str]]:
    """The same with the colours of each, for a style attribute."""
    return [(key, name, style(values) if key == SITE else packages.colors(key)) for key, name in theme_choices(values)]


def look(user, values: dict[str, str]) -> dict:
    theme = getattr(user, "theme", User.Theme.HOARDSTUFF)
    own = siteconfig.on(values["site_colors"])
    if own and theme != User.Theme.CONTRAST:
        theme = SITE
    elif theme not in packages.THEMES and theme not in User.Theme:
        theme = User.Theme.HOARDSTUFF  # theirs isn't here any more
    logos = _logos(values)
    styles = [colors] if (colors := style(values) if theme == SITE else packages.colors(theme)) else []
    if own and logos:
        styles.append(_behind_logo(_colors(values)))
    return {
        "theme": str(theme),
        "mode": str(getattr(user, "mode", User.Mode.AUTO)),
        "style": ";".join(styles),
        "logos": logos,
        "branded": own or bool(logos),
    }
