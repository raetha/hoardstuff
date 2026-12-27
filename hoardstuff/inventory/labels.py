"""Labels to print for places and things. The QR code on one opens its page.

It holds only an address with a code, which tells nothing by itself: who may see the place or thing is asked when
someone opens it. The name is on the label for whoever stands in front of it, so a place's note never is. A label
without a name has a code that nothing has yet: tags.py puts it on something once it is scanned."""

from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import urlsplit

import segno
from django.shortcuts import render
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import https, siteconfig

from . import tags
from .models import new_code
from .places import BETWEEN, Places

MOST = 300  # labels at once
MOST_COPIES = 10


@dataclass(frozen=True)
class Layout:
    """How labels lie on a page, in millimetres. *paper* is a page in app.css."""

    name: str
    paper: str
    width: float
    height: float
    columns: int = 1
    rows: int = 1
    left: float = 0
    top: float = 0
    across: float = 0  # from the left side of one label to that of the next

    @property
    def each(self) -> int:
        return self.columns * self.rows

    @property
    def style(self) -> str:
        gap = self.across - self.width if self.across else 0
        return (
            f"--w:{self.width}mm;--h:{self.height}mm;--columns:{self.columns};"
            f"--left:{self.left}mm;--top:{self.top}mm;--gap:{gap:.3f}mm"
        )


LAYOUTS = {
    "cut": Layout(gettext_lazy("Plain paper, to cut out"), "any", 90, 45, 2, 5),
    "5160": Layout(gettext_lazy("Avery 5160: 30 on a Letter sheet"), "letter", 66.675, 25.4, 3, 10, 4.763, 12.7, 69.85),
    "5163": Layout(gettext_lazy("Avery 5163: 10 on a Letter sheet"), "letter", 101.6, 50.8, 2, 5, 3.969, 12.7, 106.363),
    "l7160": Layout(gettext_lazy("Avery L7160: 21 on an A4 sheet"), "a4", 63.5, 38.1, 3, 7, 7.21, 15.15, 66.04),
    "l7163": Layout(gettext_lazy("Avery L7163: 14 on an A4 sheet"), "a4", 99.1, 38.1, 2, 7, 4.65, 15.15, 101.6),
    "62x29": Layout(gettext_lazy("Label printer, 62 × 29 mm"), "roll-62", 62, 29),
    "57x32": Layout(gettext_lazy("Label printer, 57 × 32 mm"), "roll-57", 57, 32),
    "50x30": Layout(gettext_lazy("Label printer, 50 × 30 mm"), "roll-50", 50, 30),
}


def site(request) -> str:
    """The address people open, or without that setting the one this page was opened at."""
    try:
        address = https.web_address(siteconfig.get("url"))
    except ValueError:
        address = ""
    return address or f"{request.scheme}://{request.get_host()}"


def only_here(site: str) -> bool:
    """Whether this address leads other devices to themselves."""
    host = urlsplit(site).hostname or ""
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def _picture(address: str) -> str:
    return mark_safe(
        segno.make(address, error="m", micro=False)
        .svg_inline(border=4, light="#fff", dark="#000", omitsize=True)
        .replace("<svg ", '<svg aria-hidden="true" ', 1)  # the words beside it say where it leads
    )


def _number(text: str, least: int, most: int) -> int:
    return min(max(int(text), least), most) if text.isdecimal() and len(text) < 6 else least


def address(site: str, code: str) -> str:
    return site + reverse("at", args=[code])


class Label:
    """What is on one of them: a place, a thing, or only a code."""

    def __init__(self, name: str, code: str, about: str = "", *, bare: bool = False):
        self.name, self.code, self.about, self.bare = name, code, about, bare
        self.picture = ""


def _chosen(request, places: Places, ticked: set[int]) -> list[Label]:
    asked = request.GET
    inside, around = "inside" in asked, "around" in asked
    found = []
    for place in places:
        if place.pk in ticked or (inside and any(step.pk in ticked for step in place.trail)):
            about = BETWEEN.join(step.name for step in place.trail[:-1]) if around else ""
            found.append(Label(place.name, place.code, about))
    for item in tags.with_labels(request.user, numbers(asked.get("things", ""))):
        found.append(Label(item.called, tags.label_of(item), item.maker))
    bare = _number(asked.get("bare", ""), 0, MOST)
    return found + [Label(code, code, bare=True) for code in (new_code() for _each in range(bare))]


def numbers(text: str) -> list[int]:
    """The numbers of things in an address: 1,2,3."""
    return [int(one) for one in text.split(",") if one.isdecimal() and len(one) < 19][:MOST]


def labels(request):
    asked, places = request.GET, Places(request.user)
    ticked = {place.pk for pk in asked.getlist("place") if (place := places.get(pk))}
    chosen = _chosen(request, places, ticked)
    size = asked.get("size", "")
    size = size if size in LAYOUTS else "cut"
    layout, here = LAYOUTS[size], site(request)
    copies, used = _number(asked.get("copies", ""), 1, MOST_COPIES), _number(asked.get("used", ""), 0, layout.each - 1)
    total = len(chosen) * copies
    chosen = chosen[: MOST // copies]
    for label in chosen:
        label.picture = _picture(address(here, label.code))
    spots = [None] * used + [label for label in chosen for _copy in range(copies)]
    things = numbers(asked.get("things", ""))
    context = {
        "places": places, "ticked": ticked, "inside": "inside" in asked, "layouts": LAYOUTS.items(), "size": size,
        "layout": layout, "copies": copies, "most_copies": MOST_COPIES, "used": used, "around": "around" in asked,
        "total": total, "printed": len(chosen) * copies, "site": here, "only_here": only_here(here),
        "asked": "size" in asked, "bare": _number(asked.get("bare", ""), 0, MOST), "most": MOST,
        "things": ",".join(map(str, things)), "total_things": len(things),
        "sheets": [spots[at : at + layout.each] for at in range(0, len(spots), layout.each)] if chosen else [],
        "title": _("Print labels"),
    }  # fmt: skip
    return render(request, "labels.html", context)
