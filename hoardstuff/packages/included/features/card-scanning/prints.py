"""The fingerprint of a card.

It is 256 bits that say how light and colour go up and down over a card, coarsely. Two pictures of one card differ in a
few of them, and those of two cards in many. The phone makes it (files/cards.js), so the picture never leaves that. Here
it is made for the list of all known cards. Both have to make the same one, bit for bit."""

import math
from functools import cache

SIDE = 32
BITS = (128, 64, 64)  # of the light and of the two colours
LONG = sum(BITS) // 8


@cache
def _waves() -> tuple[list[tuple[int, int]], list[list[float]]]:
    coarsest = sorted((3 * down + 4 * across, down, across) for down in range(SIDE) for across in range(SIDE))
    waves = [[math.cos(math.pi * (2 * i + 1) * wave / (2 * SIDE)) for i in range(SIDE)] for wave in range(SIDE)]
    return [(down, across) for _far, down, across in coarsest[1:]], waves


def fingerprint(small: list[tuple[int, int, int]]) -> bytes:
    """Of a picture that shows a whole card and nothing else, made SIDE wide and high: its colours, row by row."""
    light, blue, red = [], [], []
    for r, g, b in small:
        grey = 0.299 * r + 0.587 * g + 0.114 * b
        light.append(grey)
        blue.append(b - grey)
        red.append(r - grey)
    coarsest, waves = _waves()
    bits = 0
    for grid, count in zip((light, blue, red), BITS, strict=True):
        rows = [grid[start : start + SIDE] for start in range(0, SIDE * SIDE, SIDE)]
        across = {
            wave: [math.sumprod(row, waves[wave]) for row in rows] for wave in {pair[1] for pair in coarsest[:count]}
        }
        for down, wave in coarsest[:count]:
            bits = bits << 1 | (math.sumprod(across[wave], waves[down]) > 0)
    return bits.to_bytes(LONG)
