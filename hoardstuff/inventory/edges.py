"""Finds the spine, or the side of a box, in a photo that someone took of it: four corners, however it was held. Also
finds a painting on a wall, for artwork.py.

A spine has four straight sides, two of them long, and that is what this looks for. It takes no model that learned
from pictures, and the photo stays on this server. See "Photos of spines" in docs/architecture.md, also for how
often it is right."""

import math
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFilter

from hoardstuff.seeing.model import np  # there, so that it never takes every core

COARSE = 320  # pixels of the longer side, to find it
FINE = 1000  # and to put its edges in the right place
STEP = 4.0  # pixels between the places along a spine where it may start or stop
LINES = 36  # how many of the clearest lines are looked at
FAINT = 14.0  # how much light changes at an edge that counts for half
MISSING = 0.2  # an edge that counts for less than this isn't there
LEAN = math.radians(14)  # how far two long sides may be from parallel, in a photo from an angle
TILTS = np.radians([-16, -11, -7, -3.5, 0, 3.5, 7, 11, 16])  # of its ends
ALIKE = 0.75  # two guesses that share this much are one

# What makes a guess a good one. Tried on real photos: twice or half as much of any of these does worse.
SIDES = 0.55  # how clear its long sides are
WEAKER, STRONGER = 0.33, 0.12  # how clear its two ends are
ENOUGH = 0.6  # an end is no better for being clearer than this: a band across a spine often is
SIZE = 0.35  # how much of the photo it fills
OFF = -0.5  # how far it is from the middle
GAPS = -0.4  # how much of its long sides isn't there
SPLIT, WHOLE = -0.8, 0.55  # how much clearer than this a line inside goes all along it: then it is two things
PAST = -0.05  # how clearly they go on past its ends: then it is only a part of one

Corners = list[tuple[float, float]]


class Shape(NamedTuple):
    """What the thing to find may look like."""

    narrowest: float  # its width for its height
    widest: float
    shortest: float  # its height for the longer side of the photo


SPINE = Shape(0.03, 0.85, 0.25)
PAINTING = Shape(0.2, 1.1, 0.35)  # also a square one. One that lies is found by its other two sides


class _Slopes:
    """How much, and in which direction, light and colour change at each place of a picture."""

    def __init__(self, picture: Image.Image, longest: int):
        scale = min(1.0, longest / max(picture.size))
        size = [max(8, round(length * scale)) for length in picture.size]
        small = picture.resize(size, Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(0.8))
        light = np.asarray(small, dtype=np.float32)
        across, down = np.zeros_like(light), np.zeros_like(light)
        across[:, 1:-1] = (light[:, 2:] - light[:, :-2]) / 2
        down[1:-1] = (light[2:] - light[:-2]) / 2
        # The colour that changes most counts, so that red beside a green of the same light is an edge too.
        most = (across**2 + down**2).argmax(axis=2)[..., None]
        self.across = np.take_along_axis(across, most, 2)[..., 0]
        self.down = np.take_along_axis(down, most, 2)[..., 0]
        self.high, self.wide = self.across.shape

    def along(self, x, y, turn):
        """From 0 to 1, how much of an edge there is at these places, for a line whose normal has this angle."""
        column, row = np.rint(x).astype(np.int32), np.rint(y).astype(np.int32)
        inside = (column >= 0) & (column < self.wide) & (row >= 0) & (row < self.high)
        place = np.where(inside, row * self.wide + column, 0)
        change = np.abs(self.across.take(place) * np.cos(turn) + self.down.take(place) * np.sin(turn))
        return np.where(inside, change / (change + FAINT), 0)


def _lines(slopes: _Slopes) -> list[tuple[float, float]]:
    """The clearest straight lines, each as the angle of its normal and its distance from the middle."""
    strength = np.hypot(slopes.across, slopes.down)
    rows, columns = np.nonzero(strength > 5)
    strong = strength[rows, columns]
    weight = strong / (strong + FAINT)
    turn = np.arctan2(slopes.down[rows, columns], slopes.across[rows, columns])
    x, y = columns - slopes.wide / 2, rows - slopes.high / 2
    turns = 120
    step = math.pi / turns
    reach = int(math.hypot(slopes.wide, slopes.high) / 2) + 2
    votes = np.zeros((turns, 2 * reach + 1), dtype=np.float32)
    nearest = np.rint(turn / step).astype(np.int32)
    for off in range(-3, 4):
        which = (nearest + off) % turns
        angle = which * step
        distance = np.rint(x * np.cos(angle) + y * np.sin(angle)).astype(np.int32) + reach
        votes += np.bincount(which * votes.shape[1] + distance, weight, votes.size).reshape(votes.shape)
    votes[:, 1:-1] += (votes[:, :-2] + votes[:, 2:]) / 2
    found = []
    for _i in range(LINES):
        which, distance = np.unravel_index(votes.argmax(), votes.shape)
        if votes[which, distance] < 12:
            break
        found.append((which * step, float(distance - reach)))
        # What lies beside it is the same line. After the last angle comes the first, on the other side.
        for row in range(which - 4, which + 5):
            middle = distance if 0 <= row < turns else 2 * reach - distance
            votes[row % turns, max(0, middle - 3) : middle + 4] = 0
    return found


def _between(slopes: _Slopes, one, other, lines, shape: Shape):
    """The best places for a spine whose long sides are on these two lines: how good each is, and its corners."""
    (a, p), (b, q) = one, other
    if abs(a - b) > math.pi / 2:  # the same direction, said the other way around
        b, q = (b - math.pi if b > a else b + math.pi), -q
    if abs(a - b) > LEAN:
        return
    if p > q:
        a, p, b, q = b, q, a, p
    middle = (a + b) / 2
    cos, sin = math.cos(middle), math.sin(middle)  # the way across the spine; along it is (-sin, cos)

    def at(u, v):
        return slopes.wide / 2 + u * cos - v * sin, slopes.high / 2 + u * sin + v * cos

    half = math.hypot(slopes.wide, slopes.high) / 2
    places = np.arange(-half, half, STEP)
    # How far across each long side is, at each of these places, as far as that is in the photo.
    left = (p - places * math.sin(a - middle)) / math.cos(a - middle)
    right = (q - places * math.sin(b - middle)) / math.cos(b - middle)
    x, y = at((left + right) / 2, places)
    longest = max(slopes.wide, slopes.high)
    fine = right - left > shape.narrowest * shape.shortest * longest
    fine &= (x > 0) & (x < slopes.wide) & (y > 0) & (y < slopes.high)
    places, left, right, x, y = (some[fine] for some in (places, left, right, x, y))
    width, mid = right - left, (left + right) / 2
    start, stop = np.triu_indices(len(places), round(shape.shortest * longest / STEP))
    long = places[stop] - places[start]
    wide = (width[start] + width[stop]) / 2
    ok = (wide < shape.widest * long) & (wide > shape.narrowest * long)
    if not ok.any():
        return
    start, stop, long, wide = start[ok], stop[ok], long[ok], wide[ok]

    # A line a pixel to the side still counts, since a spine is never quite straight.
    beside = np.array([[-1], [0], [1]])
    sides = [slopes.along(*at(line + beside, places), turn).max(axis=0) for line, turn in ((left, a), (right, b))]
    both = 0.8 * np.minimum(*sides) + 0.2 * np.maximum(*sides)
    clear = np.concatenate([[0], np.cumsum(both)])
    gone = np.concatenate([[0], np.cumsum(np.convolve(np.minimum(*sides), np.ones(3) / 3, "same") < MISSING)])
    parts = (np.arange(10) + 0.5) / 10
    across = (left[:, None] + width[:, None] * parts)[:, None, :]
    down = places[:, None, None] + (across - mid[:, None, None]) * np.tan(TILTS)[:, None]
    ends = slopes.along(*at(across, down), middle + math.pi / 2 + TILTS[:, None]).mean(axis=2)
    tilt, end = ends.argmax(axis=1), np.minimum(ends.max(axis=1), ENOUGH)

    inner = np.zeros(len(start))
    for turn, away in _inside(lines, middle, a, b):
        line = (away - places * math.sin(turn - middle)) / math.cos(turn - middle)
        apart = (line - left) / width
        amid = (apart > 0.12) & (apart < 0.88)
        if not amid.any():
            continue
        seen = np.where(amid, slopes.along(*at(line + beside, places), turn).max(axis=0), 0)
        seen = np.concatenate([[0], np.cumsum(seen)])
        inner = np.maximum(inner, (seen[stop + 1] - seen[start]) / (stop - start + 1))

    beyond = round(0.05 * longest / STEP)
    first, last = np.maximum(start - beyond, 0), np.minimum(stop + 1 + beyond, len(places))
    past = (clear[start] - clear[first] + clear[last] - clear[stop + 1]) / beyond
    much = stop - start + 1
    off = np.hypot((x[start] + x[stop]) / 2 / slopes.wide - 0.5, (y[start] + y[stop]) / 2 / slopes.high - 0.5)
    good = (
        SIDES * (clear[stop + 1] - clear[start]) / much
        + WEAKER * np.minimum(end[start], end[stop])
        + STRONGER * np.maximum(end[start], end[stop])
        + SIZE * np.minimum(np.sqrt(long * wide / (slopes.wide * slopes.high)), 0.6)
        + OFF * off
        + GAPS * (gone[stop + 1] - gone[start]) / much
        + PAST * past
        + SPLIT * np.maximum(inner - WHOLE, 0)
    )
    for _i in range(3):
        best = good.argmax()
        if good[best] < 0:
            return
        corners = []
        for i in (start[best], stop[best]):
            lean = math.tan(TILTS[tilt[i]])
            corners += [at(edge, places[i] + (edge - mid[i]) * lean) for edge in (left[i], right[i])]
        yield float(good[best]), [corners[0], corners[1], corners[3], corners[2]]
        good[(np.abs(start - start[best]) < 3) & (np.abs(stop - stop[best]) < 3)] = -1


def _inside(lines, middle: float, a: float, b: float):
    """The lines that go about the same way as a spine, said the way its sides are."""
    for turn, away in lines:
        if turn - middle > math.pi / 2:
            turn, away = turn - math.pi, -away
        elif turn - middle < -math.pi / 2:
            turn, away = turn + math.pi, -away
        if min(a, b) - 0.06 < turn < max(a, b) + 0.06:
            yield turn, away


def _settle(slopes: _Slopes, corners: Corners, room: float) -> Corners:
    """Moves each side by up to *room* pixels to where its edge is."""
    settled = []
    steps = np.arange(-math.ceil(room), math.ceil(room) + 1)
    one, other = (some[..., None] for some in np.meshgrid(steps, steps, indexing="ij"))
    parts = (np.arange(60) + 0.5) / 60
    where = np.rint(one + (other - one) * parts).astype(np.int32) - steps[0]
    # Where all are alike, it stays.
    stays = 0.002 * (np.abs(one) + np.abs(other))[..., 0] / room
    for i in range(4):
        (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
        turn = math.atan2(y2 - y1, x2 - x1) + math.pi / 2
        cos, sin = math.cos(turn), math.sin(turn)
        away = steps[:, None]
        seen = slopes.along(x1 + (x2 - x1) * parts + away * cos, y1 + (y2 - y1) * parts + away * sin, turn)
        sums = seen[where, np.arange(60)].mean(axis=2) - stays
        a, b = np.unravel_index(sums.argmax(), sums.shape)
        x1, y1, x2, y2 = x1 + steps[a] * cos, y1 + steps[a] * sin, x2 + steps[b] * cos, y2 + steps[b] * sin
        turn = math.atan2(y2 - y1, x2 - x1) + math.pi / 2
        settled.append((turn, x1 * math.cos(turn) + y1 * math.sin(turn)))
    return [_crossing(settled[i - 1], settled[i]) for i in range(4)]


def _crossing(one, other) -> tuple[float, float]:
    (a, p), (b, q) = one, other
    under = math.sin(b - a)
    return (p * math.sin(b) - q * math.sin(a)) / under, (q * math.cos(a) - p * math.cos(b)) / under


def _shared(one: Corners, other: Corners, size) -> float:
    """How much of the two together is in both."""
    masks = []
    for corners in (one, other):
        mask = Image.new("1", size)
        ImageDraw.Draw(mask).polygon(corners, fill=1)
        masks.append(np.asarray(mask))
    return (masks[0] & masks[1]).sum() / max(1, (masks[0] | masks[1]).sum())


def find(picture: Image.Image, most: int = 3, shape: Shape = SPINE) -> list[Corners]:
    """Where the spine, or another *shape*, may be in a photo, the likeliest first: four corners in percent of its
    width and height, in their order around it. Empty when nothing looks like one."""
    slopes = _Slopes(picture, COARSE)
    lines = _lines(slopes)
    guesses = [
        guess
        for i, line in enumerate(lines)
        for other in lines[:i]
        for guess in _between(slopes, line, other, lines, shape)
    ]
    guesses.sort(key=lambda guess: guess[0], reverse=True)
    kept: list[Corners] = []
    for _good, corners in guesses[:200]:
        if all(_shared(corners, other, (slopes.wide, slopes.high)) < ALIKE for other in kept):
            kept.append(corners)
            if len(kept) == most:
                break
    fine = _Slopes(picture, FINE)
    up = fine.wide / slopes.wide
    found = []
    for corners in kept:
        settled = _settle(fine, [((x + 0.5) * up, (y + 0.5) * up) for x, y in corners], 2 * up)
        found.append(
            [
                (float(np.clip(100 * x / fine.wide, 0, 100)), float(np.clip(100 * y / fine.high, 0, 100)))
                for x, y in settled
            ]
        )
    return found


def clearness(picture: Image.Image, corners: Corners) -> float:
    """How clear the faintest of the four sides is, from 0 to 1. One along the edge of the photo counts as clear."""
    slopes = _Slopes(picture, FINE)
    places = [(x * slopes.wide / 100, y * slopes.high / 100) for x, y in corners]
    parts = (np.arange(200) + 0.5) / 200
    beside = np.arange(-2, 3)[:, None]
    sides = []
    for (x1, y1), (x2, y2) in zip(places, places[1:] + places[:1], strict=True):
        turn = math.atan2(y2 - y1, x2 - x1) + math.pi / 2
        x, y = x1 + (x2 - x1) * parts, y1 + (y2 - y1) * parts
        seen = slopes.along(x + beside * math.cos(turn), y + beside * math.sin(turn), turn).max(axis=0)
        outside = (np.minimum(x, y) < 6) | (x > slopes.wide - 7) | (y > slopes.high - 7)
        sides.append(float(np.where(outside, 1, seen).mean()))
    return min(sides)
