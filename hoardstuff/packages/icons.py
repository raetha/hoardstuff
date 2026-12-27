"""The icon of a package: `icon.svg` in its folder, of plain paths in a box of 24 by 24.

It is never served as a file. Pages draw it from the few attributes that are known here, so nothing else that an SVG
file can hold, such as a script or a link, gets anywhere. A path that says no colour takes that of the words around it.
Like the rest of what checks a package, this needs nothing but Python."""

import re
from pathlib import Path
from xml.etree import ElementTree
from xml.etree.ElementTree import ParseError

FILE = "icon.svg"
LARGEST = 12 * 1024  # bytes: each page that shows it has it whole
MOST = 16  # paths
SVG = "{http://www.w3.org/2000/svg}"
_COLOR = r"none|currentColor|#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?"
OF_PATH = {
    "d": r"[Mm][MmLlHhVvCcSsQqTtAaZz0-9eE,.+\s-]*",
    "fill": _COLOR,
    "fill-rule": "nonzero|evenodd",
    "stroke": _COLOR,
    "stroke-width": r"\d{1,2}(\.\d{1,3})?",
    "stroke-linecap": "butt|round|square",
    "stroke-linejoin": "miter|round|bevel",
}

type Icon = tuple[dict[str, str], ...]  # the attributes of each path


def _paths(content: bytes) -> list[dict[str, str]]:
    """Raises ValueError with what is wrong."""
    if len(content) > LARGEST:
        raise ValueError(f"it is larger than {LARGEST // 1024} KB")
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise ValueError("it can't have a DOCTYPE")
    try:
        top = ElementTree.fromstring(content)
    except (ParseError, LookupError, ValueError) as exc:
        raise ValueError(f"it can't be read: {exc}") from exc
    if top.tag != f"{SVG}svg" or top.attrib != {"viewBox": "0 0 24 24"}:
        raise ValueError('it has to start with <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">')
    if any(one.tag != f"{SVG}path" or len(one) for one in top):
        raise ValueError("it can only have paths in it, beside each other")
    return [dict(one.attrib) for one in top]


def known(paths) -> Icon:
    """The paths, when each only says what a path here can. Raises ValueError. Also for what the marketplace's list
    says."""
    if not isinstance(paths, list) or not 1 <= len(paths) <= MOST:
        raise ValueError(f"it needs 1 to {MOST} paths")
    for path in paths:
        if not isinstance(path, dict) or "d" not in path:
            raise ValueError("each path needs a “d”")
        for name, value in path.items():
            if name not in OF_PATH:
                raise ValueError(f"a path can't have “{name[:40]}”: only {', '.join(OF_PATH)}")
            if not isinstance(value, str) or not re.fullmatch(OF_PATH[name], value, re.ASCII):
                raise ValueError(f"the “{name}” of a path can't be “{str(value)[:40]}”")
    return tuple(paths)


def read(folder: Path) -> Icon:
    """The icon of what is in a folder, or nothing when it has none. Raises ValueError with what is wrong."""
    try:
        return known(_paths((folder / FILE).read_bytes()))
    except FileNotFoundError:
        return ()
