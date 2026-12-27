"""Which card it is that the camera sees. A plugin knows what all cards look like (plugins/recognizing.py). This asks
the sources for those that it finds, with every printing that has the same picture."""

from hashlib import sha256

from django.core.cache import cache
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import card_games
from hoardstuff.plugins.recognizing import LONG, Recognizer

from . import PAGE, Result, answering, doubt, every_source
from .candidate import Candidate
from .http import SourceError

COULD_BE = 20  # cards that the phone lays beside the one in hand
WIDER = 75  # cards that look alike, among which the other printings of the first are


def pictured(known: Recognizer | None, guesses: list[bytes]) -> Result:
    """The cards that look most like one, by its fingerprint. *guesses* are of one card: where its edges could be."""
    result = Result("", pictured=True)
    asked_before = "pictured:" + sha256(b"".join(guesses)).hexdigest()
    if found := cache.get(asked_before):
        return found
    if known is None:
        result.problems.append(_("Cards can't be recognized yet. Try again in a few minutes, or type the name."))
        return result
    matches = known.nearest(guesses, WIDER)
    asked: dict[str, list[str]] = {}
    for place, match in enumerate(matches):
        plugin, numbers = every_source().get(match.source), asked.setdefault(match.source, [])
        if plugin and (place < PAGE or len(numbers) < plugin.together):
            numbers.append(match.source_id)
    found = {}
    for key, numbers in asked.items():
        if numbers and (plugin := every_source()[key]).can("by_id") and plugin.ready():
            found |= {(key, one.source_id): one for one in result.ask(plugin, "by_ids", numbers, "cards")}
    result.candidates = [found[at] for match in matches if (at := (match.source, match.source_id)) in found]
    if matches and matches[0].off == 0:
        # The phone laid the card beside the picture of this one and it fits, so it isn't another card.
        result.candidates = printings(result)
    if result.candidates:
        result.guess = matches[0].guess
        # The same art can be on many printings of a card, and those are what it is about. Other cards that look a
        # little like it are only there in case the first isn't the one.
        same = printings(result)
        near = {(match.source, match.source_id) for match in matches[:PAGE]}
        others = [one for one in result.candidates if one not in same and (one.source, one.source_id) in near]
        result.candidates = same + others
        _add_look_alikes(result, known, guesses)
    if not result.problems:
        # The page asks for the printings to compare them, and then for the results.
        cache.set(asked_before, result, 10 * 60)
    return result


# What a closer look can find on a card, as edition.js of the plugin calls it, and what the page then says.
TOLD_BY = {
    "border": gettext_lazy("the border"),
    "corners": gettext_lazy("the shape of the corners"),
    "frame": gettext_lazy("the edge of the frame"),
    "sign": gettext_lazy("the set's sign"),
    "print": gettext_lazy("the small print at the bottom"),
    "name": gettext_lazy("the line with the name"),
    "text": gettext_lazy("the text and its layout"),
    "art": gettext_lazy("the picture"),
    "number": gettext_lazy("the number in the small print"),
    "code": gettext_lazy("the letters of the set in the small print"),
    "year": gettext_lazy("the year in the small print"),
}


def could_be(known: Recognizer, guesses: list[bytes]) -> list[dict]:
    """The cards that one could be, for the phone to lay beside it: only a few look alike to a fingerprint and to the
    eye. Each has the address of a small picture."""
    found = []
    for match in known.apart(known.nearest(guesses, 3 * WIDER), COULD_BE):
        plugin = every_source().get(match.source)
        if plugin and (scan := plugin.scan_of(match.source_id, match.side, match.printed.picture)):
            found.append({"print": match.print, "guess": match.guess, "off": match.off, "picture": scan})
    return found


def printings(result: Result) -> list[Candidate]:
    """Those among the found cards that are the first one in another printing, and that one."""
    first = result.candidates[0] if result.candidates else None
    return [one for one in result.candidates if (one.source, one.title) == (first.source, first.title)]


def closer(result: Result, order: list[str], likeliest: int, told_by: str, foil: str = "") -> None:
    """Puts the printings of a card in the order that a closer look at the whole card found (edition.js of the plugin).
    It comes from the page, so it can only sort what was found here."""
    known = {one.source_id: one for one in reversed(printings(result))}
    if not order or not set(order) <= set(known):
        return
    sorted_out = [known[number] for number in dict.fromkeys(order)]
    taken = {id(one) for one in sorted_out}
    result.candidates = sorted_out + [one for one in result.candidates if id(one) not in taken]
    if told_by in TOLD_BY and 0 < likeliest < len(sorted_out):
        result.likeliest, result.told_by = likeliest, TOLD_BY[told_by]
    if foil in ("0", "1"):
        for one in sorted_out:
            since = every_source()[one.source].game.small_print.foil_since
            if not since or (one.year or 0) < since:
                continue
            # The mark says foil or not, and nothing about which kind of foil.
            could = [finish for finish in one.finishes if (finish == card_games.REGULAR) != (foil == "1")]
            one.finish_seen = could[0] if len(could) == 1 else ""


def _add_look_alikes(result: Result, known: Recognizer, guesses: list[bytes]) -> None:
    """Puts the printings that a photo can't tell apart together, also those that weren't among the nearest. Which of
    them is nearest says nothing, only which group is: that is about the colour of the border."""
    title = result.candidates[0].title
    for place, first in enumerate(result.candidates):
        plugin = every_source()[first.source]
        if first.title != title or not plugin.can("look_alikes"):
            continue
        try:
            with answering(plugin):
                groups = [doubt.candidates(group) for group in plugin.look_alikes(first)]
        except SourceError as exc:
            result.problems.append(str(exc))
            return
        if not any(groups):
            continue
        numbers = {one.source_id for group in groups for one in group}
        off = known.off(guesses, first.source, numbers)
        far = LONG * 8
        groups.sort(key=lambda group: min((off.get(one.source_id, far) for one in group), default=far))
        alike = [one for group in groups for one in group]
        for one in alike:
            one.source = first.source
        before = result.candidates[:place]
        after = [one for one in result.candidates[place:] if (one.source, one.source_id) not in
                 {(first.source, number) for number in numbers}]  # fmt: skip
        result.candidates, result.look_alikes = before + alike + after, True
        return
