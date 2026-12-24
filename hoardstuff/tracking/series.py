"""Matches a series at a service, which is one thing there, with the sets of its seasons that someone has here."""

from collections import defaultdict
from dataclasses import replace
from datetime import date

from hoardstuff.importing.saving import show_of, simple
from hoardstuff.inventory import seasons
from hoardstuff.plugins import Read, Record, Season, Status


class Sets:
    """Which of these things are of which series. Only what says which seasons it has counts."""

    def __init__(self, items, shows: list[Record], numbers: dict[int, str]):
        """*numbers* has what the service calls each thing, by its key here, as far as that was found out before."""
        self._found = defaultdict(list)
        by_number = {show.ids["tmdb"]: show for show in shows if show.ids.get("tmdb")}
        by_name, by_title = {show.source_id: show for show in shows}, defaultdict(list)
        for show in shows:
            by_title[simple(show.title)].append(show)
        for item in items:
            if not seasons.read(item.data):
                continue
            if number := show_of(item):
                show = by_number.get(number)
            elif not (show := by_name.get(numbers.get(item.pk))):
                named = by_title[simple(item.title)]
                # Its year is that of a season or a disc, so never before the series began.
                fits = [one for one in named if not item.year or not one.year or item.year >= one.year]
                show = fits[0] if len(named) == len(fits) == 1 else None
            if show:
                self._found[show.source_id].append(item)

    def of(self, show: Record) -> list:
        return self._found.get(show.source_id, [])


def how_far(seen: dict[int, Season], held: list[str]) -> dict:
    """How far someone is with a set of these seasons. Specials don't count: lists have far more than any disc."""
    parts = [seen.get(int(number)) or Season() for number in held if number != seasons.SPECIALS]
    if not any(part.seen for part in parts):
        return {"status": "", "finished": ""}
    if any(part.seen < max(part.episodes, 1) for part in parts):
        return {"status": Status.READING.value, "finished": ""}
    dates = [part.last for part in parts]
    return {"status": Status.READ.value, "finished": max(dates).isoformat() if all(dates) else ""}


def about(show: Record, held: list[str], far: dict, of: int) -> Record:
    """What a service says about a set with the seasons *held*, out of a series that has *of* seasons."""
    status, regular = Status(far["status"]) if far["status"] else None, {int(n) for n in held} - {0}
    if status is Status.READING and show.status is Status.STOPPED:
        status = Status.STOPPED
    rated = show.season_ratings.get(int(held[0])) if len(held) == 1 else None
    if not rated and of and regular >= set(range(1, of + 1)):
        rated = show.rating  # what someone thinks of the series says little about one season
    return replace(
        show, data={**show.data, "seasons": held}, status=status, rating=rated,
        year=show.year if 1 in regular else None,
        reads=[Read(finished=date.fromisoformat(far["finished"]))] if far["finished"] else [],
        owned=set(held) <= set(seasons.read(show.data)),
    )  # fmt: skip


def name_of(show: Record, number: str) -> str:
    return f"{show.source_id}@{number}"


def names_of(record: Record) -> list[str]:
    """What to remember a record by that was added, so that it isn't added again."""
    if record.show and record.source_id:
        return [name_of(record, number) for number in seasons.read(record.data)]
    return [record.source_id]
