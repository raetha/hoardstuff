"""Whether colours can be read on each other, by the measure of the web's accessibility guidelines (WCAG)."""

INK, PAPER, BLACK = "#1f1428", "#ffffff", "#000000"
READABLE = 4.5  # what WCAG asks of text; 3 is for lines and shapes


def _channels(color: str) -> list[int]:
    return [int(color[i : i + 2], 16) for i in (1, 3, 5)]


def luminance(color: str) -> float:
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in _channels(color))]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(one: str, other: str) -> float:
    """From 1, the same, to 21, black on white."""
    dark, light = sorted((luminance(one), luminance(other)))
    return (light + 0.05) / (dark + 0.05)


def text_on(color: str) -> str:
    """Whichever of ink and white reads better on *color*, or black where neither is strong enough."""
    best = max((INK, PAPER), key=lambda text: contrast(text, color))
    return best if contrast(best, color) >= READABLE else BLACK


def mix(color: str, other: str, share: float) -> str:
    """*color* with that *share* of *other* in it."""
    pairs = zip(_channels(color), _channels(other), strict=True)
    return "#{:02x}{:02x}{:02x}".format(*(round(a + (b - a) * share) for a, b in pairs))


def stand_out(color: str, ink: str, grounds: list[str], ratio: float) -> str:
    """*color*, moved towards *ink* as far as it takes to have that contrast with every one of *grounds*."""
    for step in range(21):
        moved = mix(color, ink, step / 20)
        if all(contrast(moved, ground) >= ratio for ground in grounds):
            return moved
    return ink
