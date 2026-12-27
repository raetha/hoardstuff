"""What HoardStuff's own pages show of the bundles that things are in, such as decks."""

from hoardstuff.plugins import running

from . import keeping, kinds


def counted(request, bundle):
    """A bundle with how much is in it now, as its plugin says it."""
    bundle.counted = running.size_of(request, bundle, keeping.inside_of(bundle))
    return bundle


def of_item(user, item) -> dict:
    """What the page of a thing shows: for each kind, what it is in and what it can go in."""
    shelf = item.collection
    fitting = [kind for kind in kinds.holding() if kind.fits(shelf)]
    if not fitting:
        return {}
    keeping.tell(item)
    can, found = item.can_change(user), []
    for kind in fitting:
        others = keeping.open_to(kind, shelf, user) if can else []
        rows = [row for row in item.bundled if kinds.of(row.bundle) == kind]
        for row in rows:
            row.can_change = row.bundle in others
            row.part_name = kind.words.parts.get(row.part, "") if row.part != kind.parts[0] else ""
        start = running.start_address(kind, shelf) if can and not others else ""
        found.append({"words": kind.words, "rows": rows, "others": others, "start": start})
    return {"bundled": found}


def tell_takeable(user, shelf, rows, items) -> None:
    """Gives the bundle of each of these inventory.whereabouts rows `takeable`: whether this person can take all of
    these things out of it."""
    if not any(row.inside for row in rows):
        return
    can = {item.pk for item in items if item.collection_id == shelf.pk and item.can_change(user)}
    for row in rows:
        if row.inside:
            bundle = row.inside[0].bundle
            ours = bundle.collection_id == shelf.pk and keeping.can_change(bundle, user)
            bundle.takeable = ours and all(one.item_id in can for one in row.inside)


def tell_found(bundle, shelf, user, candidates) -> None:
    """While things are scanned into a bundle: gives each result `could_go`, the copies here that could go in it, each
    with `free` and where the rest are."""
    own = {}
    for found in candidates:
        here = [item for item in (found.owned, *found.others) if item and item.collection_id == shelf.pk]
        found.could_go = list({item.pk: item for item in here if item.can_change(user)}.values())
        own |= {item.pk: item for item in found.could_go}
    rows = keeping.rows_of(own.values())
    for found in candidates:
        for item in found.could_go:
            its = rows.get(item.pk, [])
            item.free = item.copies - sum(row.count for row in its)
            item.elsewhere_in = list(dict.fromkeys(row.bundle for row in its if row.bundle_id != bundle.pk))
            item.away = item.copies - item.free - sum(row.count for row in its if row.bundle_id == bundle.pk)
        found.could_go = [item for item in found.could_go if item.free or item.away]
