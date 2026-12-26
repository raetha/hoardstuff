"""Photos of art: where the image itself is in one, and where its frame is, so that both can be kept without the wall
around them. The keywords then come from the image alone."""

from PIL import Image

from . import cropping, edges

LOOKED_AT = 8  # guesses
EVEN = 3.5  # how much wider a frame may be on one side than on another, seen from an angle
NARROWEST = 0.012  # of a frame, for the photo's longer side
LEAST = 0.3  # how much of what is in the frame has to be image
SURE, SURE_FRAMED = 0.33, 0.26  # how clear and large it has to be. A frame that fits around it says something too
WHOLE = [(0, 0), (100, 0), (100, 100), (0, 100)]


def is_art(kind) -> bool:
    return kind.lookup == kind.Lookup.ART


def is_whole(corners) -> bool:
    """Whether these are the corners of the photo itself."""
    return all(abs(x - at_x) <= 1 and abs(y - at_y) <= 1 for (x, y), (at_x, at_y) in zip(corners, WHOLE, strict=True))


def look(picture: Image.Image):
    """The same as find(), but without an image when that may just as well be something in the painting."""
    image, frame = find(picture)
    if image is None:
        return None, None
    part = _area(image, picture.size) / (picture.width * picture.height)
    if edges.clearness(picture, image) * part**0.5 < (SURE_FRAMED if frame else SURE):
        return None, None
    return image, frame


def find(picture: Image.Image):
    """The corners of the image and those of its frame, in percent as cropping.around() has them. Either is None when
    it isn't there or can't be told."""
    guesses = [cropping.around(corners) for corners in edges.find(picture, LOOKED_AT, edges.PAINTING)]
    if not guesses:
        return None, None
    image = guesses[0]
    if around := [one for one in guesses[1:] if _frames(one, image, picture.size)]:
        return image, max(around, key=lambda one: _area(one, picture.size))
    # The frame may be the clearest of the two.
    if inside := [one for one in guesses[1:] if _frames(image, one, picture.size)]:
        return inside[0], image
    return image, None


def _frames(outer, inner, size) -> bool:
    """Whether the first goes around the second as a frame does, about as wide on every side."""
    widths = []
    for i in range(4):
        (x1, y1), (x2, y2) = (_pixels(outer[j % 4], size) for j in (i, i + 1))
        long = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        for x, y in (_pixels(inner[j % 4], size) for j in (i, i + 1)):
            widths.append(((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) / max(long, 1))
    sides = [(widths[i] + widths[i + 1]) / 2 for i in range(0, 8, 2)]
    if min(widths) < NARROWEST * max(size) or max(sides) > EVEN * min(sides):
        return False
    return _area(inner, size) > LEAST * _area(outer, size)


def _pixels(corner, size):
    return corner[0] * size[0] / 100, corner[1] * size[1] / 100


def _area(corners, size) -> float:
    places = [_pixels(corner, size) for corner in corners]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(places, places[1:] + places[:1], strict=True))) / 2
