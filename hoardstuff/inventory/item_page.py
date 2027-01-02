"""The page of one thing, for who can open its collection and for a public link."""

from django.contrib.auth.decorators import login_not_required
from django.db.models import prefetch_related_objects
from django.shortcuts import render

from hoardstuff import lookup, public_links, siteconfig
from hoardstuff.bundles import showing as bundled
from hoardstuff.files import views as files
from hoardstuff.importing.models import Unfilled
from hoardstuff.lending import loans
from hoardstuff.lending import views as lending
from hoardstuff.lists import views as lists
from hoardstuff.plugins import parts as plugins
from hoardstuff.seeing import views as seeing
from hoardstuff.tracking import views as tracking
from hoardstuff.tracking.models import Personal
from hoardstuff.wishes import stores

from . import additions, boxes, columns, copies, looks, missing, private, seasons, subjects, values, whereabouts
from . import series as whole_series
from .access import open_item, open_public_item, shelve, shelves_of, targets_for
from .finding import linked
from .item_views import own_values
from .models import ADDS, Item
from .places import Places

IN_A_BAY = 40  # of the thing's series
NEAR = 100  # other copies and editions, or things that could be one
SHOWN, COPIES = 24, 500  # how many of those are on the page, and of the copies of a card


def item(request, pk):
    """The page of a thing. The collections of its type are where its other copies are, and where it can go."""
    user, thing = request.user, open_item(request.user, pk)
    shelves = shelves_of(user, type=thing.collection.type_id) | {thing.collection_id: thing.collection}
    places = Places(user)
    others = Item.objects.none()
    if thing.maker:
        others = thing.collection.items.filter(maker=thing.maker).exclude(work_key=thing.work_key)
        others = others.order_by("year", "sort_title")
    series = Item.objects.none()
    if thing.series_key:
        series = thing.collection.items.filter(series_key=thing.series_key)
        series = copies.piles(series, thing.collection).order_by(*whole_series.IN_ORDER)
        others = others.exclude(series_key=thing.series_key)
        series = list(series[:IN_A_BAY])
    others = list(copies.piles(others, thing.collection)[:12])
    for other in [*others, *series]:
        other.collection = thing.collection
    boxes.tell(thing, *others, *series)
    can_edit = thing.can_change(request.user)
    places.tell(thing)
    borrowing = lending.of_item(user, thing)
    tagged = list(thing.tags.all()) if private.knows(thing, user) else []
    private.withhold(user, thing)
    values.tell(user, thing)
    links, pictures = linked(thing), list(thing.pictures.all())
    can_price = can_edit and values.can_ask(thing, request.user)

    same_work = _same_work(user, thing, shelves, places)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall),
        "makers": links["maker"],
        # A set of cards isn't what they are about, so it leads to that set here.
        "series_href": subjects.href(thing.series) if thing.collection.type.series_label != "Set" else "",
        "facts": [{**fact, "linked": links.get(f"data.{fact['key']}")} for fact in thing.details],
        "others": others, "source_name": lookup.source_name(thing.source),
        "credit": lookup.credit(thing.source), "can_edit": can_edit,
        **_series_of(user, thing, series, shelves), **same_work,
        **_card_copies(user, thing, same_work["twins"], pictures, places),
        "can_cut": thing.collection.type.has.framed,
        "pictures": pictures, "other_side": _other_side(thing, pictures), "glance": columns.glance(thing),
        "asked_again": can_edit and thing.source in lookup.asked_again(),
        "own_values": own_values(thing) if can_edit else [],
        "could_be_same": _could_be_same(thing, shelves) if can_edit else [],
        "can_add": thing.collection.role in ADDS, "can_price": can_price,
        "price_page": values.page_of(thing),
        "price_coming": can_price and not thing.market and values.is_coming(thing),
        "market_source": lookup.source_name(thing.market.source) if thing.market else "",
        "contents": _contents(user, thing), "box": _box_of(thing), "tags": tagged,
        **_goes_with(user, thing, shelves, can_edit=can_edit),
        "waiting": Unfilled.objects.filter(item=thing).first() if can_edit else None,
        "several": len(thing.collection.people) > 1, "targets": targets_for(user, thing, shelves.values()),
        "along": [one for one in additions.that_go_along(thing, user) if one.can_move(user)],
        **files.shown(user, thing, can_edit=can_edit), **seeing.of_item(thing, can_edit=can_edit),
    }  # fmt: skip
    kind = thing.collection.type.lookup
    page, search = stores.at_amazon(thing, kind, thing.amazon, siteconfig.get("amazon_site"))
    # What was made once isn't for sale there under its name.
    context |= {"amazon_page": page, "amazon_search": search if thing.collection.type.has.in_shops else ""}
    context |= borrowing | tracking.shown(user, thing) | lists.of_item(user, thing) | bundled.of_item(user, thing)
    context["plugin_parts"] = plugins.of_item(request, thing)
    away = thing.lent and not thing.lent.free
    if not thing.box_id and not context.get("movable") and not away:
        context["open_places"] = places.open_to(thing)
    return render(request, "item.html", context)


@login_not_required
def public_item(request, token, pk):
    thing = open_public_item(token, pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall),
        "source_name": lookup.source_name(thing.source), "credit": lookup.credit(thing.source),
        "facts": thing.details, "box": _box_of(thing), "glance": columns.glance(thing),
    }  # fmt: skip
    boxes.tell(thing)
    context["contents"] = _contents(None, thing)
    here = {thing.collection_id: thing.collection}
    context["goes_with"] = additions.bases_of(thing, here, all_names=False)
    if thing.collection.type.additions:
        context["additions"] = {"had": shelve(additions.with_it(thing, here), here)}
    return public_links.unlisted(render(request, "item.html", context))


def _other_side(thing, pictures: list):
    """The back of a card or coin: the first picture beside the one that is its cover."""
    if thing.look.shape not in ("card", "coin", "note") or not thing.cover:
        return None
    # Beside the picture that a source has of a card, a photo is of someone's own copy, which stands further down.
    if thing.collection.type.has.one_card and any(p.source_url and p.name == thing.cover for p in pictures):
        return None
    return next((picture for picture in pictures if picture.name != thing.cover), None)


def _series_of(user, thing, items: list[Item], shelves: dict) -> dict:
    """What stands on the shelf of a thing's series, and what is missing there."""
    by_maker = whole_series.way_of(thing.collection) == "maker"
    made = whole_series.key_of(thing, "maker") if by_maker else ""
    found = {"made_by": made if made not in whole_series.NOBODY else ""}
    if not items:
        return found
    if whole_series.is_quiet(thing.collection):
        return found | {"series": items if len(items) > 1 else [], "quiet": True}
    layout = whole_series.lay_out(user, thing.collection, [thing.series_key], shelves)[thing.series_key]
    row = layout.on_shelf(thing.collection) if len(items) < IN_A_BAY else items
    return found | {"series": row if len(row) > 1 else [], "layout": layout}


def _goes_with(user, thing, shelves: dict, *, can_edit: bool) -> dict:
    """What this thing goes with, and what goes with it: what is here, and what a source lists beside that."""
    if not thing.collection.type.additions:
        return {}
    shown, bases = additions.lay_out(user, thing, shelves), additions.bases_of(thing, shelves, all_names=can_edit)
    copies.tell_whose(user, *shown.had)
    adds = thing.collection.role in ADDS
    for spot in shown.spots:
        spot.add = missing.to_add(thing.collection, spot.member) if adds else ""
        spot.wish = missing.to_wish(thing.collection, spot.member)
    return {
        "goes_with": bases, "additions": shown, "can_ask_additions": can_edit and additions.can_ask(thing),
        "additions_source": lookup.source_name(shown.row.source) if shown.row and shown.row.source else "",
        # A board game's expansions are few, and why someone looks. Add-ons can be dozens of costumes.
        "open_missing": thing.collection.type.has.few_additions,
    }  # fmt: skip


def _contents(user, thing) -> list[Item]:
    """What is in a box, with what this person said about each."""
    found = list(thing.contents.order_by("series_place", "year", "sort_title", "pk")) if thing.inside else []
    for item in found:
        item.collection = thing.collection
    if user:
        _tell_yours(user, found)
    return found


def _tell_yours(user, items: list[Item]) -> None:
    """Gives each thing what this person noted about it, as `yours`."""
    known = {item.pk: item for item in items}
    for mine in Personal.objects.filter(user=user, item__in=known):
        mine.item = known[mine.item_id]
        mine.item.yours = mine


def _box_of(thing) -> Item | None:
    """The box a thing is in. Whoever sees the one sees the other."""
    if thing.box_id:
        thing.box.collection = thing.collection
    return thing.box


def _same_work(user, thing, shelves: dict, places: Places) -> dict[str, list[Item]]:
    """The other copies of this very edition, and the other editions and formats, in any collection this person can
    see."""
    others = Item.objects.filter(collection__in=list(shelves)).exclude(pk=thing.pk).select_related("box", "owner")
    # Of a card every copy counts. A land can come in hundreds of printings, which would leave no room for them.
    of_card = others.filter(card_key=thing.card_key).order_by("pk")[:COPIES] if thing.card_key else []
    near = others.filter(copies.near(thing)).exclude(pk__in=[other.pk for other in of_card])
    near = shelve([*of_card, *near.order_by("year", "pk")[:NEAR]], shelves)
    private.withhold(user, *near)
    found = {"twins": [], "editions": []}
    for other in near:
        if copies.same(thing, other) or copies.one_card(thing, other):
            found["twins"].append(other)
        elif thing.work_key and other.work_key == thing.work_key:
            found["editions"].append(other)
    series = seasons.overview(thing, found["editions"] + found["twins"])
    found = {"twins": found["twins"][: max(SHOWN, len(of_card))], "editions": found["editions"][:SHOWN]}
    _tell_yours(user, found["twins"])
    places.tell(*found["twins"])
    loans.tell(user, *found["twins"])
    copies.tell_whose(user, *found["twins"], *found["editions"])
    if found["twins"]:
        prefetch_related_objects([thing, *found["twins"]], "pictures")
        copies.tell_joinable(thing, found["twins"], user, places)
    return {**found, "series_sets": series}


def _card_copies(user, thing, twins: list[Item], pictures: list, places: Places) -> dict:
    """The copies of a card that this person sees, this one among them, each with its own photos and what sets it
    apart. They are always in the same order, so that nothing moves from one to the next."""
    if not thing.collection.type.has.one_card:
        return {}
    values.tell(user, *twins)
    thing.photos = copies.own_photos(thing, pictures)
    for other in twins:
        other.photos = copies.own_photos(other)
        other.can_photograph = other.can_change(user)
    found = sorted([thing, *twins], key=lambda item: item.pk)
    whereabouts.tell(user, found)
    together = [one for one in found if one.collection_id == thing.collection_id or one.belongs_to in (user, None)]
    rows = whereabouts.of(user, together, places) if sum(one.copies for one in together) > 1 else []
    bundled.tell_takeable(user, thing.collection, rows, found)
    as_good = copies.any_of(thing)
    return {
        "whereabouts": rows if places or len(rows) > 1 or any(row.inside for row in rows) else [],
        "most_inside": sum(one.copies for one in as_good),
        "any_free": any(one.free for one in found if one in as_good),
        "movable": whereabouts.movable(user, together, places) if rows and places else [], "all_places": places,
        "is_card": True, "photos": thing.photos, "card_copies": found if twins else [],
        "copies_in_all": sum(one.copies for one in found),
        "most_at_once": max((one.copies for one in found), default=1),
    }  # fmt: skip


def _could_be_same(thing, shelves: dict) -> list[Item]:
    """Things by the same maker that aren't known as editions of this one, in case they are."""
    if not thing.maker:
        return []
    others = Item.objects.filter(collection__in=shelves, maker=thing.maker).exclude(pk=thing.pk)
    return shelve(others.exclude(work_key=thing.work_key).order_by("sort_title")[:NEAR], shelves)
