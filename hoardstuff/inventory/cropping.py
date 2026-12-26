"""Straightening a part of a photo: what lies between four corners, as if seen from the front."""

import math

from django.utils.translation import gettext as _
from PIL import Image

from .covers import BadPicture


def around(corners):
    """Four corners in their order around, clockwise, from the one nearest the top left."""
    x, y = (sum(some) / 4 for some in zip(*corners, strict=True))
    turned = sorted(corners, key=lambda corner: math.atan2(corner[1] - y, corner[0] - x))
    first = min(range(4), key=lambda i: sum(turned[i]))
    return turned[first:] + turned[:first]


def in_pixels(picture: Image.Image, corners) -> list | None:
    """Corners in percent as places in the picture, in the order of around(). None when they aren't those of a shape
    that a flat thing can have in a photo."""
    corners = around([(x * picture.width / 100, y * picture.height / 100) for x, y in corners])
    for i in range(4):
        (x1, y1), (x2, y2), (x3, y3) = corners[i - 2], corners[i - 1], corners[i]
        if (x2 - x1) * (y3 - y2) - (y2 - y1) * (x3 - x2) <= 0:
            return None
    return corners


def size_between(places) -> tuple[float, float]:
    """How wide and high the part between four places from in_pixels() is, in pixels."""
    top, right, bottom, left = (math.dist(places[i], places[(i + 1) % 4]) for i in range(4))
    return (top + bottom) / 2, (left + right) / 2


def pull(picture: Image.Image, corners, size: tuple[int, int]) -> Image.Image:
    """What is between these places in the picture, the top left one first, at this size."""
    size = (max(1, size[0]), max(1, size[1]))
    return picture.transform(size, Image.Transform.PERSPECTIVE, _projection(size, corners), Image.Resampling.BICUBIC)


def flat(picture: Image.Image, corners, *, shape: float | None = None, least: int = 60) -> Image.Image:
    """What is between four corners, in percent, the way up that it is in the photo. *shape* is how wide the thing is
    for its height, where that is known: a photo from an angle makes it look narrower. Raises BadPicture when it can't
    be, or when it has fewer than *least* pixels on a side."""
    if (places := in_pixels(picture, corners)) is None:
        raise BadPicture(_("the corners have to be at its four corners"))
    wide, high = size_between(places)
    if min(wide, high) < least:
        raise BadPicture(_("that part is too small"))
    if shape:
        shape = 1 / shape if (wide > high) != (shape > 1) else shape  # it lies on its side
        wide, high = max(wide, high * shape), max(high, wide / shape)
    return pull(picture, places, (round(wide), round(high)))


def _projection(size, corners) -> tuple:
    """What Pillow needs to find the place in a photo for each place in the straight picture."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
    dx1, dx2, dx3 = x1 - x2, x3 - x2, x0 - x1 + x2 - x3
    dy1, dy2, dy3 = y1 - y2, y3 - y2, y0 - y1 + y2 - y3
    under = dx1 * dy2 - dx2 * dy1
    g, h = (dx3 * dy2 - dx2 * dy3) / under, (dx1 * dy3 - dx3 * dy1) / under
    wide, high = size
    return (
        (x1 - x0 + g * x1) / wide, (x3 - x0 + h * x3) / high, x0,
        (y1 - y0 + g * y1) / wide, (y3 - y0 + h * y3) / high, y0,
        g / wide, h / high,
    )  # fmt: skip
