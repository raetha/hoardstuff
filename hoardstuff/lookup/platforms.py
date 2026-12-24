"""What games are played on: one name for each, however a source or a shop writes it."""

import re

# Our name, and what others call it. A name inside another, such as Xbox in Xbox One, comes after it.
_KNOWN = (
    ("Nintendo Switch 2", r"(nintendo )?switch 2"),
    ("Nintendo Switch", r"nintendo switch|switch"),
    ("PlayStation 5", r"play ?station ?5|ps5"),
    ("PlayStation 4", r"play ?station ?4|ps4"),
    ("PlayStation 3", r"play ?station ?3|ps3"),
    ("PlayStation 2", r"play ?station ?2|ps2"),
    ("PlayStation Vita", r"(play ?station|ps) ?vita"),
    ("PlayStation Portable", r"play ?station portable|(sony )?psp"),
    ("PlayStation", r"play ?station( ?1)?|ps1|psx"),
    ("Xbox Series X|S", r"xbox series [xs]( ?([|/&]|and) ?(series )?[xs])?"),
    ("Xbox One", r"xbox one"),
    ("Xbox 360", r"xbox ?360"),
    ("Xbox", r"(microsoft |original )?xbox"),
    ("Windows", r"pc \(microsoft windows\)|(microsoft )?windows|pc( dvd| cd)?(-rom)?"),
    ("Mac", r"mac ?os( x)?|macintosh|mac"),
    ("Linux", r"linux"),
    ("DOS", r"(ms-?|pc )?dos"),
    ("Wii U", r"(nintendo )?wii ?u"),
    ("Wii", r"(nintendo )?wii"),
    ("GameCube", r"(nintendo )?game ?cube"),
    ("Nintendo 64", r"nintendo 64|n64"),
    ("Super Nintendo", r"super nintendo( entertainment system)?|super famicom|snes"),
    ("NES", r"nintendo entertainment system|family computer( disk system)?|famicom|nes"),
    ("Nintendo 3DS", r"(new )?(nintendo )?3ds"),
    ("Nintendo DS", r"nintendo dsi?|nds"),
    ("Game Boy Advance", r"(nintendo )?game ?boy advance|gba"),
    ("Game Boy Color", r"(nintendo )?game ?boy colou?r|gbc"),
    ("Game Boy", r"(nintendo )?game ?boy"),
    ("Virtual Boy", r"virtual boy"),
    ("Dreamcast", r"(sega )?dreamcast"),
    ("Sega Saturn", r"sega saturn"),
    ("Sega CD", r"(sega|mega)[ -]cd"),
    ("Sega Genesis / Mega Drive", r"(sega )?mega drive([/ ]genesis)?|sega genesis"),
    ("Sega Master System", r"(sega )?master system([/ ]mark iii)?"),
    ("Sega Game Gear", r"(sega )?game gear"),
    ("Neo Geo", r"neo[ -]?geo( aes| cd| pocket( colou?r)?)?"),
    ("TurboGrafx-16 / PC Engine", r"turbografx-?16([/ ]pc engine)?|pc engine"),
    ("3DO", r"3do( interactive multiplayer)?"),
    ("Atari 2600", r"atari 2600"),
    ("Atari Jaguar", r"atari jaguar"),
    ("Atari Lynx", r"atari lynx"),
    ("Commodore 64", r"commodore (c)?64([/ ]128([/ ]max)?)?|c64"),
    ("Amiga", r"(commodore )?amiga"),
    ("ZX Spectrum", r"zx spectrum"),
)  # fmt: skip
# Where digital copies are bought and kept.
SHOPS = ["Steam", "GOG", "Epic Games", "itch.io", "PlayStation Store", "Nintendo eShop", "Xbox"]
NAMES = [*(name for name, _ in _KNOWN), "Other"]
_WHOLE = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in _KNOWN]
# On a box these are only ever words of a title, or too short to be sure of.
_NOT_IN_SHOPS = {"Nintendo Switch": "nintendo switch", "Mac": r"mac ?os( x)?|macintosh", "Amiga": "commodore amiga"}
_IN_SHOPS = re.compile(
    "|".join(rf"(?P<p{i}>\b(?:{_NOT_IN_SHOPS.get(name, pattern)})(?!\w))" for i, (name, pattern) in enumerate(_KNOWN)),
    re.IGNORECASE,
)


def ours(name: str) -> str:
    """Our name for what a source calls a platform, or nothing for one that isn't in the list."""
    return next((ours for ours, pattern in _WHOLE if pattern.fullmatch(name.strip())), "")


def from_shop(title: str) -> tuple[str, str]:
    """A shop's title without the platform, and the platform. That is empty when several are named.

    Shops put it last, so a platform further to the front, as in "Wii Sports (Wii)", is part of the name."""
    found = []
    while match := next(reversed(list(_IN_SHOPS.finditer(title))), None):
        after = title[match.end() :]
        # Once one is off, only one that is now at the end is another.
        if found and after.strip(" ,/&|+-([{)]}"):
            break
        left = title[: match.start()] + " " + after
        if not re.search(r"\w", left):
            break
        found.append(_KNOWN[int(match.lastgroup[1:])][0])
        title = left
    named = set(found)
    return title, found[0] if len(named) == 1 else ""
