"""Labels to print for places. The QR code on one opens the place's page.

It holds only an address with the place's code, which tells nothing by itself: who may see the place is asked
when someone opens it. The name is on the label for whoever stands in front of it, so its note never is."""

import re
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

from .models import Place
from .places import Places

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


def code_in(text: str) -> str:
    """The code of a place, when this is what a label says. Whatever server it names, it is only looked for here."""
    found = re.search(rf"/at/([{Place.LETTERS}]{{{Place.CODE}}})/?$", text.strip(), re.IGNORECASE)
    return found[1].upper() if found else ""


def _site(request) -> str:
    """The address people open, or without that setting the one this page was opened at."""
    try:
        address = https.web_address(siteconfig.get("url"))
    except ValueError:
        address = ""
    return address or f"{request.scheme}://{request.get_host()}"


def _only_here(site: str) -> bool:
    """Whether this address leads other devices to themselves."""
    host = urlsplit(site).hostname or ""
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def _picture(address: str) -> str:
    return mark_safe(
        segno.make(address, error="m", micro=False).svg_inline(border=4, light="#fff", dark="#000", omitsize=True)
    )


def _number(text: str, least: int, most: int) -> int:
    return min(max(int(text), least), most) if text.isdecimal() and len(text) < 6 else least


def labels(request):
    asked, places = request.GET, Places(request.user)
    ticked = {place.pk for pk in asked.getlist("place") if (place := places.get(pk))}
    inside = "inside" in asked
    chosen = [
        place for place in places if place.pk in ticked or (inside and any(step.pk in ticked for step in place.trail))
    ]
    size = asked.get("size", "")
    size = size if size in LAYOUTS else "cut"
    layout, site = LAYOUTS[size], _site(request)
    copies, used = _number(asked.get("copies", ""), 1, MOST_COPIES), _number(asked.get("used", ""), 0, layout.each - 1)
    total = len(chosen) * copies
    chosen = chosen[: MOST // copies]
    for place in chosen:
        place.picture = _picture(site + reverse("at", args=[place.code]))
    spots = [None] * used + [place for place in chosen for _copy in range(copies)]
    context = {
        "places": places, "ticked": ticked, "inside": inside, "layouts": LAYOUTS.items(), "size": size,
        "layout": layout, "copies": copies, "most_copies": MOST_COPIES, "used": used, "around": "around" in asked,
        "total": total, "printed": len(chosen) * copies, "site": site, "only_here": _only_here(site),
        "asked": "size" in asked,
        "sheets": [spots[at : at + layout.each] for at in range(0, len(spots), layout.each)] if chosen else [],
        "title": _("Print labels"),
    }  # fmt: skip
    return render(request, "labels.html", context)
