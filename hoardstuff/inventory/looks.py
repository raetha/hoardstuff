"""How things look: wall paint, spine sizes and colours. Everything here is worked out from the
item itself, so a thing keeps its look between pages and visits."""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

from hoardstuff.colors import text_on

from . import seasons

# name: (label, paint, darker paint for the board)
WALLS = {
    "plum": (_("Plum"), "#5a2348", "#3f1732"),
    "petrol": (_("Petrol"), "#0e5a63", "#083e45"),
    "brick": (_("Brick"), "#b5432c", "#852d1c"),
    "mustard": (_("Mustard"), "#e0a526", "#ad7a0f"),
    "cobalt": (_("Cobalt"), "#2747b8", "#192f82"),
    "rose": (_("Rose"), "#e58a9b", "#b95d70"),
    "moss": (_("Moss"), "#55692c", "#3a491c"),
    "slate": (_("Slate"), "#46505f", "#2f3743"),
}
WALL_CHOICES = [(key, wall[0]) for key, wall in WALLS.items()]

SPINES = [
    "#f2ede4", "#f05a45", "#1f3a8a", "#f4b81f", "#17635a", "#2a1a35", "#f08fa2", "#8fc1d4",
    "#c6d84a", "#7a2e22", "#faf7f0", "#e9793a", "#3c4a5c", "#b9a3d8", "#0f7fa8", "#94331f",
]  # fmt: skip

# Height and width of the cases games come in, where they differ from a DVD's.
# not shown from here
CASES = {
    **dict.fromkeys(("PlayStation 3", "PlayStation 4", "PlayStation 5", "PlayStation Vita"), (162, 27)),
    **dict.fromkeys(("Nintendo Switch", "Nintendo Switch 2"), (166, 23)),
    **dict.fromkeys(("Nintendo DS", "Nintendo 3DS", "PlayStation", "Dreamcast"), (132, 27)),
    **dict.fromkeys(("Game Boy", "Game Boy Color", "Game Boy Advance"), (124, 30)),
}
# shown again

THINNEST, WIDEST = 22, 92  # of the pictures of spines


def wall_style(key: str) -> str:
    _, paint, board = WALLS.get(key, WALLS["plum"])
    return f"--wall:{paint};--board:{board};--on-wall:{text_on(paint)}"


@dataclass(frozen=True)
class Look:
    height: int
    width: int
    color: str
    text: str
    art: int  # which drawn cover stands in while there is no picture
    accent: str
    digital: bool
    two_lines: bool  # the title needs, and has room for, a second line
    maker_fits: bool
    real: bool = False  # a picture of its spine covers the drawn one

    @property
    def style(self) -> str:
        return f"--h:{self.height}px;--w:{self.width}px;--c:{self.color};--t:{self.text};--a:{self.accent}"


def _number(value, default: int) -> int:
    try:
        return int(float(value))
    except TypeError, ValueError:
        return default


def _of_picture(height: int, ratio: float) -> tuple[int, int]:
    """A real spine is as tall as a drawn one of its kind, and as wide as its picture says. A very thin one is
    widened, so that it can be seen and tapped. A very wide one is made less tall."""
    if height * ratio > WIDEST:
        return round(WIDEST / ratio), WIDEST
    return height, max(THINNEST, round(height * ratio))


def of(item) -> Look:
    seed = item.seed
    shape = item.collection.type.shape
    fmt = str(item.open_value("format") or "")
    if item.collection.type.lookup == "comics" and fmt not in ("Paperback", "Hardcover"):
        height, width = 176, 24  # they are all one size
    elif shape == "book":
        small = 14 if fmt == "Paperback" else 0
        height = 166 - small + seed % 29
        width = min(56, max(24, round(_number(item.open_value("pages"), 250 + seed % 200) / 13)))
    elif shape == "case":
        height, width = (
            (162, 27) if fmt in ("Blu-ray", "4K Ultra HD") else CASES.get(item.open_value("platform"), (178, 29))
        )
    elif shape == "sleeve":
        height, width = {"CD": (128, 25), "Cassette": (116, 27), '7" single': (136, 23)}.get(fmt, (194, 25))
    elif shape == "card":
        height, width = 122 + seed % 7, 22
    else:
        height, width = 136 + seed % 54, 44 + (seed >> 8) % 26
    if shape != "box":  # a box set, or several seasons
        width += min(6 * max(item.inside - 1, len(item.open_value(seasons.FIELD) or ()) - 1, 0), 42)
    real = bool(getattr(item, "spine", ""))
    if real:
        height, width = _of_picture(height, item.spine_ratio)
    color = item.cover_color or SPINES[seed % len(SPINES)]
    accent = SPINES[(seed // 16 + 5) % len(SPINES)]
    if accent == color:
        accent = SPINES[(seed + 3) % len(SPINES)]
    # Widths of the condensed letters at the sizes app.css gives them, measured on real titles.
    room, title, maker = height - 34, len(item.called) * 6.7, len(item.maker) * 5.6
    two_lines = shape != "box" and title > room and width >= 38
    fits = shape != "box" and bool(item.maker) and not two_lines and title + maker + 10 <= room
    digital = fmt in ("Digital", "Ebook", "Audiobook")
    return Look(height, width, color, text_on(color), (seed >> 4) % 6, accent, digital, two_lines, fits, real)
