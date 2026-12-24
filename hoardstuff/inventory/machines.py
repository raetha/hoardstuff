"""What a game is played on, as a mark on its spine and its page: a little drawing, a colour and a short name.

The drawings are our own, of the kind of machine and not of anyone's logo: most makers don't let others show theirs
(docs/integrations.md, "Consoles and computers"). So several machines share one, and the name beside it says which."""

from dataclasses import dataclass

from django import template
from django.utils.html import format_html

from hoardstuff.colors import text_on

register = template.Library()

# not shown from here
_CROSS = "M{x} {y}v1.5h-1.5v1.5h1.5v1.5h1.5v-1.5h1.5v-1.5h-1.5v-1.5z"


def _cross(x, y) -> str:
    return _CROSS.format(x=x, y=y)


def _dot(x, y, r=1) -> str:
    return f"M{x - r} {y}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0z"


def _box(x, y, w, h) -> str:
    return f"M{x} {y}h{w}v{h}h{-w}z"


# On 24 by 24, filled by the even-odd rule, so that what lies inside something is cut out of it.
DRAWINGS = {
    "pad": "M7 5.5h10a5 5 0 0 1 4.9 4l1 5.8a2.9 2.9 0 0 1-5.1 2.3l-2.1-2.6H8.3l-2.1 2.6a2.9 2.9 0 0 1-5.1-2.3l1-5.8a5 "
    "5 0 0 1 4.9-4z" + _cross(6.6, 7.7) + _dot(15.4, 10.9) + _dot(18.2, 9.1),
    "flat pad": "M3 7h18a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"
    + _cross(5.2, 9.7) + _box(10, 12.7, 3.5, 1.3) + _dot(16.2, 13.2, 1.2) + _dot(19.6, 11.6, 1.2),
    "hybrid": "M4 5.5h1.6v13H4a3 3 0 0 1-3-3v-7a3 3 0 0 1 3-3zM18.4 5.5H20a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3h-1.6z"
    + _box(6.6, 5.5, 10.8, 13) + _box(8, 7.2, 8, 9.6) + _dot(3.4, 9.4, 0.9) + _dot(20.6, 14, 0.9),
    "handheld": "M7 1.5h10a1.5 1.5 0 0 1 1.5 1.5v16a3.5 3.5 0 0 1-3.5 3.5H7A1.5 1.5 0 0 1 5.5 21V3A1.5 1.5 0 0 1 7 1.5z"
    + _box(7.7, 3.8, 8.6, 7) + _cross(8.8, 13.6) + _dot(15.4, 15.3, 1.1),
    "wide": "M6 6h12a5 5 0 0 1 5 5v2a5 5 0 0 1-5 5H6a5 5 0 0 1-5-5v-2a5 5 0 0 1 5-5z"
    + _box(8, 8, 8, 8) + _cross(3.9, 9.8) + _dot(19.5, 12, 1.2),
    "folding": "M5 1.5h14a1.5 1.5 0 0 1 1.5 1.5v8.3h-17V3A1.5 1.5 0 0 1 5 1.5z"
    "M3.5 12.7h17V21a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 21z"
    + _box(7, 3.6, 10, 5.6) + _box(8.7, 14.8, 6.6, 5) + _dot(6, 17.3, 0.9) + _dot(18, 17.3, 0.9),
    "remote": "M9.5 1.5h5A1.5 1.5 0 0 1 16 3v18a1.5 1.5 0 0 1-1.5 1.5h-5A1.5 1.5 0 0 1 8 21V3a1.5 1.5 0 0 1 "
    "1.5-1.5z" + _cross(11.2, 3.6) + _dot(12, 11.4, 1.3) + _dot(12, 16, 0.8) + _dot(12, 19, 0.8),
    "goggles": "M3 6h18a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-6l-1.5-2.5h-3L9 16H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z"
    + _box(4, 8.5, 6, 4) + _box(14, 8.5, 6, 4) + "M11.2 15.5h1.6L16 22H8z",
    "desktop": "M2.5 3h19A1.5 1.5 0 0 1 23 4.5v11a1.5 1.5 0 0 1-1.5 1.5h-19A1.5 1.5 0 0 1 1 15.5v-11A1.5 "
    "1.5 0 0 1 2.5 3z" + _box(3.2, 5.2, 17.6, 9.6) + _box(10, 17, 4, 2.5) + _box(7, 19.5, 10, 2),
    "laptop": "M4.5 4h15A1.5 1.5 0 0 1 21 5.5V16H3V5.5A1.5 1.5 0 0 1 4.5 4z"
    + _box(5, 6, 14, 8) + "M1 17h22v1a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2z",
    "prompt": "M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"
    "M5 8.3l1.3-1.3 5 5-5 5L5 15.7 8.7 12z" + _box(12.5, 15.2, 6, 1.8),
    "keyboard": "M3 7h18a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"
    + "".join(_box(x, y, 2, 1.7) for y in (9, 11.7) for x in (4, 7.5, 11, 14.5, 18)) + _box(7, 14.4, 10, 1.6),
    "joystick": _dot(12, 4.5, 3) + "M11 7.5h2V14h5.5a2 2 0 0 1 2 2v5h-17v-5a2 2 0 0 1 2-2H11z" + _dot(17, 17.5, 1.3),
}  # fmt: skip

_RED, _BLUE, _NIGHT, _GREEN, _INK = "#b3202c", "#1d4fa8", "#16255c", "#2c6e2f", "#33363d"
_GREY, _VIOLET, _SKY, _WOOD, _SAND = "#6a6f78", "#54458f", "#0c6a94", "#7a4a22", "#e8b93c"
# platform: (short name, drawing, colour of its stripe)
_KNOWN = {
    "Nintendo Switch 2": ("Switch 2", "hybrid", _RED),
    "Nintendo Switch": ("Switch", "hybrid", _RED),
    "PlayStation 5": ("PS5", "pad", "#e9edf3"),
    "PlayStation 4": ("PS4", "pad", _BLUE),
    "PlayStation 3": ("PS3", "pad", _INK),
    "PlayStation 2": ("PS2", "pad", _NIGHT),
    "PlayStation Vita": ("Vita", "wide", _BLUE),
    "PlayStation Portable": ("PSP", "wide", _INK),
    "PlayStation": ("PS1", "pad", _GREY),
    "Xbox Series X|S": ("Series X", "pad", _GREEN),
    "Xbox One": ("Xbox One", "pad", _GREEN),
    "Xbox 360": ("360", "pad", _GREEN),
    "Xbox": ("Xbox", "pad", _GREEN),
    "Windows": ("PC", "desktop", _SKY),
    "Mac": ("Mac", "laptop", _GREY),
    "Linux": ("Linux", "prompt", _SAND),
    "DOS": ("DOS", "prompt", _INK),
    "Wii U": ("Wii U", "wide", _SKY),
    "Wii": ("Wii", "remote", "#dfe6ea"),
    "GameCube": ("GameCube", "pad", _VIOLET),
    "Nintendo 64": ("N64", "pad", _GREEN),
    "Super Nintendo": ("SNES", "flat pad", _VIOLET),
    "NES": ("NES", "flat pad", _GREY),
    "Nintendo 3DS": ("3DS", "folding", _RED),
    "Nintendo DS": ("DS", "folding", _GREY),
    "Game Boy Advance": ("GBA", "wide", _VIOLET),
    "Game Boy Color": ("GB Color", "handheld", _SAND),
    "Game Boy": ("Game Boy", "handheld", _GREY),
    "Virtual Boy": ("V. Boy", "goggles", _RED),
    "Dreamcast": ("Dreamcast", "pad", "#d9682a"),
    "Sega Saturn": ("Saturn", "flat pad", _INK),
    "Sega CD": ("Sega CD", "flat pad", _INK),
    "Sega Genesis / Mega Drive": ("Genesis", "flat pad", _INK),
    "Sega Master System": ("Master S.", "flat pad", _RED),
    "Sega Game Gear": ("G. Gear", "wide", _INK),
    "Neo Geo": ("Neo Geo", "joystick", _SAND),
    "TurboGrafx-16 / PC Engine": ("TG-16", "flat pad", "#d9682a"),
    "3DO": ("3DO", "flat pad", _INK),
    "Atari 2600": ("2600", "joystick", _WOOD),
    "Atari Jaguar": ("Jaguar", "flat pad", _RED),
    "Atari Lynx": ("Lynx", "wide", _INK),
    "Commodore 64": ("C64", "keyboard", _WOOD),
    "Amiga": ("Amiga", "keyboard", _SKY),
    "ZX Spectrum": ("Spectrum", "keyboard", _INK),
}
# shown again
COMPUTERS = ("Windows", "Mac", "Linux")


@dataclass(frozen=True)
class Machine:
    name: str  # as in the list of platforms
    short: str
    drawing: str
    color: str
    shop: str = ""  # where a digital copy lives, such as Steam

    @property
    def text(self) -> str:
        return text_on(self.color)

    @property
    def says(self) -> str:
        """What fits on a spine. For a digital copy on a computer, the shop says more than the computer."""
        return self.shop if self.shop and self.name in COMPUTERS and len(self.shop) < 12 else self.short


def of(platform, shop="") -> Machine | None:
    known = _KNOWN.get(platform)
    return Machine(platform, *known, shop=shop or "") if known else None


@register.simple_tag
def drawn(machine):
    """Its drawing. The name always stands beside it, so it is only a picture."""
    return format_html(
        '<svg class="machine" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" '
        'd="{}"/></svg>',
        DRAWINGS[machine.drawing],
    )
