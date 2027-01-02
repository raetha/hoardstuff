"""What people made of two copies, once they are counted as one thing (inventory/copies.py)."""

from decimal import Decimal

from .models import Link, OutsideId, Personal

NOTED = ("status", "pages_read", "seconds_heard", "rating", "review", "reads", "times")


def _noted(mine: Personal) -> dict:
    return {name: str(said) if isinstance(said := getattr(mine, name), Decimal) else said for name in NOTED}


def join(item, other) -> dict:
    """Moves what each person said about *other*, and what services know it by, to *item*. Gives what part() needs:
    the rows that moved, and what was said before and after where both had some. Nobody is ever shown that."""
    moved = {"personal": [], "outside": [], "noted": {}}
    kept = {mine.user_id: mine for mine in Personal.objects.filter(item=item)}
    for theirs in Personal.objects.filter(item=other):
        if mine := kept.get(theirs.user_id):
            before = _noted(mine)
            _together(mine, theirs)
            mine.save()
            moved["noted"][str(mine.pk)] = [before, _noted(mine)]
        else:
            moved["personal"].append(theirs.pk)
            Personal.objects.filter(pk=theirs.pk).update(item=item)
    there = set(OutsideId.objects.filter(item=item).values_list("user_id", "service"))
    for number in OutsideId.objects.filter(item=other):
        if (number.user_id, number.service) not in there:
            moved["outside"].append(number.pk)
            OutsideId.objects.filter(pk=number.pk).update(item=item)
        elif number.remote_id:
            _dont_add(number)
    return moved


def part(item, other, moved: dict) -> None:
    """The opposite. What someone said again since they were joined stays."""
    Personal.objects.filter(pk__in=moved["personal"], item=item).update(item=other)
    OutsideId.objects.filter(pk__in=moved["outside"], item=item).update(item=other)
    for mine in Personal.objects.filter(pk__in=[int(pk) for pk in moved["noted"]], item=item):
        before, after = moved["noted"][str(mine.pk)]
        if _noted(mine) == after:
            for name, said in before.items():
                setattr(mine, name, Decimal(said) if name == "rating" and said is not None else said)
            mine.save()


def _together(mine: Personal, other: Personal) -> None:
    """One person's word about both. Where the two differ, the last one counts, and no review or date is lost."""
    last, first = sorted((mine, other), key=lambda one: one.changed_at, reverse=True)
    reads = [*first.reads, *(read for read in last.reads if read not in first.reads)]
    reviews = dict.fromkeys(filter(None, (first.review, last.review)))
    status, far = last.status or first.status, last if last.status else first
    values = {
        "status": status, "pages_read": far.pages_read, "seconds_heard": far.seconds_heard,
        "rating": first.rating if last.rating is None else last.rating, "review": "\n\n".join(reviews),
        "reads": sorted(reads, key=lambda read: read.get("finished") or "9999"),
        "times": max(first.times, last.times, sum("finished" in read for read in reads)),
    }  # fmt: skip
    for name, value in values.items():
        setattr(mine, name, value)


def _dont_add(number: OutsideId) -> None:
    """A service that has both copies would otherwise bring the second one back."""
    for link in Link.objects.filter(connection__user=number.user_id, connection__service=number.service):
        folders = link.connection.state.get("folders", {})  # it can be in any of them: see syncing._number
        names = [number.remote_id, *(f"{number.remote_id}@{folder}" for folder in folders)]
        link.added = [*link.added, *(name for name in names if name not in link.added)]
        link.save(update_fields=["added"])
