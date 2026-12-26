"""What an export holds: all that one person can see of some collections, and nothing else.

What someone paid, their notes and the like are only for its owner and the collection's managers: see
inventory/private.py. Someone can also take only their own things, from every collection they are in.

Places come from Places, for whoever asks. History and what a source says are for those who may change the
thing, as on its page.

importing/restoring.py reads it back in. Whatever is added here has to be brought back there."""

from datetime import date, datetime
from decimal import Decimal

from django.core.files.storage import default_storage
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.text import slugify

from hoardstuff import BUILD, lookup, siteconfig
from hoardstuff.accounts.models import PREFERENCES, User
from hoardstuff.decks import keeping as decks
from hoardstuff.files import keeping
from hoardstuff.inventory import covers, details, places, private, undoing, values
from hoardstuff.inventory.access import shelves_of
from hoardstuff.inventory.home_views import SECTIONS
from hoardstuff.inventory.models import Collection
from hoardstuff.inventory.series import key_of
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import by_item
from hoardstuff.lists.models import ThingList
from hoardstuff.tracking.models import OutsideId, Personal
from hoardstuff.wishes.models import WishList

from . import linked

FORMAT = 1  # raise it when something in the file changes its name or meaning


def _name(path: str) -> str:
    """How the file names a detail: details.pages is `pages` inside a thing's `details`."""
    return path.replace("data.", "details.", 1)


def _plain(value):
    """A value as JSON has it."""
    if isinstance(value, datetime):
        return timezone.localtime(value).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return float(value) if isinstance(value, Decimal) else value


def _filled(**values) -> dict:
    return {key: _plain(value) for key, value in values.items() if value not in (None, "", [], {})}


def _shared(thing) -> dict:
    """Who a collection or list is shared with, by name. The address of a public link stays a secret."""
    found = [
        _filled(
            **{"with": str(share.group or share.user)}, kind="group" if share.group else "person",
            role=getattr(share, "role", "add" if getattr(share, "adds", False) else ""),
        )
        for share in thing.memberships.all()
    ]  # fmt: skip
    return {"shared": found} if found else {}


def _person(user) -> str:
    return str(user) if user else ""


class Export:
    """The *document* to write, and the *files* that go beside it, by name: where each picture or file is stored."""

    def __init__(self, user, shelves: list[Collection], *, pictures: bool = False, papers: bool = False,
                 mine: bool = False, let_go: bool = False, whole: bool = False):  # fmt: skip
        """*whole* also takes what isn't in any of these collections: all their lists, places and wish lists."""
        self.user, self.shelves, self.pictures, self.papers = user, shelves, pictures, papers
        self.mine, self.let_go = mine, let_go
        self.places, self.lists = places.Places(user), by_item(user)
        self.seen = shelves_of(user)
        self.files: dict[str, str] = {}
        self.told: set[int] = set()  # the things that are in it
        self.places_used: set[int] = set()
        self.numbers: dict[int, dict] = {}  # what other services know their things by
        for item, service, number in OutsideId.objects.filter(
            user=user, item__collection__in=[shelf.pk for shelf in shelves]
        ).exclude(remote_id="").order_by("service").values_list("item_id", "service", "remote_id"):  # fmt: skip
            self.numbers.setdefault(item, {})[service] = number
        self.document = {
            "@context": linked.CONTEXT,
            "format": "hoardstuff-export",
            "format_version": FORMAT,
            "made_by": f"HoardStuff {BUILD}",
            "made_at": _plain(timezone.now()),
            "exported_by": str(user),
            **({"everything": True} if whole else {}),
            "currency": siteconfig.get("currency"),
            "collections": [found for shelf in shelves if (found := self._collection(shelf))["items"] or not mine],
        }
        if known := self._places(whole):
            self.document["places"] = known
        if listed := self._lists(whole):
            self.document["lists"] = listed
        if whole and (wished := [self._wish_list(found) for found in WishList.objects.filter(owner=user)]):
            self.document["wish_lists"] = wished
        if whole and (chosen := self._settings()):
            self.document["settings"] = chosen

    def _settings(self) -> dict:
        """What this person chose for themselves. A collection on their home page goes by its place in this file."""
        user, chosen = self.user, {}
        for name in PREFERENCES:
            if (value := getattr(user, name)) != User._meta.get_field(name).default:
                chosen[name] = value
        if muted := sorted(user.muted.values_list("kind", flat=True)):
            chosen["emails_off"] = muted
        if user.home:
            places = {f"shelf-{shelf.pk}": number for number, shelf in enumerate(self.shelves)}
            chosen["home"] = {
                name: [places.get(key, key) for key in user.home.get(name, ()) if key in places or key in SECTIONS]
                for name in ("order", "hidden")
            }
        return chosen

    def _places(self, whole: bool) -> list[dict]:
        """The places that things are in and the ones around them, or all this person knows of."""
        used = {step.pk for place in self.places if place.pk in self.places_used for step in place.trail}
        return [
            _filled(
                id=place.pk,
                path=[step.name for step in place.trail],
                note=place.note,
                family=_person(place.family),
                code=place.code,  # what a printed label says
                tags=[self._tag(tag) for tag in place.tags.all()],
            )  # fmt: skip
            for place in self.places
            if whole or place.pk in used
        ]

    def _lists(self, whole: bool) -> list[dict]:
        found = []
        for one in ThingList.objects.filter(owner=self.user).prefetch_related(
            "memberships__user", "memberships__group"
        ):
            things = [
                {"id": entry.item_id, "added_at": _plain(entry.added_at)}
                for entry in one.entries.order_by("added_at", "pk")
                if entry.item_id in self.told
            ]
            if whole or things:
                found.append(
                    _filled(name=one.name, note=one.note, wall=one.wall, made_at=one.created_at)
                    | ({"favorites": True} if one.favorites else {}) | _shared(one) | {"things": things}
                )  # fmt: skip
        return found

    def _wish_list(self, found) -> dict:
        """Never what others mark as a gift: the list's owner isn't to know that there is any."""
        wishes = found.wishes.select_related("type").prefetch_related("links").order_by("pk")
        return {
            **_filled(name=found.name, note=found.note, wall=found.wall, made_at=found.created_at),
            "gifts": found.gifts, **_shared(found), "wishes": [self._wish(wish) for wish in wishes],
        }  # fmt: skip

    def _wish(self, wish) -> dict:
        told = _filled(
            title=wish.title, maker=wish.maker, year=wish.year, identifier=wish.identifier, note=wish.note,
            count=wish.count, added_at=wish.added_at, got_at=wish.got_at, found=wish.found,
            type=self._type(wish.type) if wish.type else None,
            links=[
                _filled(url=link.url, shop=link.shop, price=link.price, currency=link.currency, seen_at=link.priced_at)
                for link in wish.links.all()
            ],
        )  # fmt: skip
        if wish.most_wanted:
            told["most_wanted"] = True
        stored = covers.path(wish.cover) if wish.cover else ""
        if stored and self.pictures and default_storage.exists(stored):
            told["picture"] = f"pictures/wish-{slugify(wish.title)[:60] or 'thing'}-{wish.pk}.jpg"
            self.files[told["picture"]] = stored
        return told

    @staticmethod
    def _type(kind) -> dict:
        """Enough to make it again, together with the collection's fields. A wish names one without its fields."""
        return _filled(
            key=kind.slug, name=kind.name, noun=kind.noun, maker=kind.maker_label, lookup=kind.lookup,
            shape=kind.shape, view=kind.view, sections=kind.sections, additions=kind.additions,
        ) | {"built_in": kind.builtin, "signable": kind.signable}  # fmt: skip

    def _series(self, shelf, items) -> list[dict]:
        """What someone said about a series. What is in it, a source can say again."""
        keys = {("", item.series_key) for item in items}
        keys |= {("maker", key_of(item, "maker")) for item in items}
        rows = shelf.series.exclude(Q(off=False) & Q(left_out=[])).order_by("series_key", "by")
        return [
            _filled(name=row.name, by=row.by, left_out=row.left_out) | {"off": row.off}
            for row in rows
            if (row.by, row.series_key) in keys
        ]

    @staticmethod
    def _slot_books(shelf) -> list[dict]:
        """Coin books and stamp books. What fills them, the things say themselves."""
        return [
            _filled(
                name=book.name, printed=book.printed, maker=book.maker, face_value=book.face_value, lines=book.lines,
                left_out=book.left_out, made_at=book.created_at,
            )
            for book in shelf.slot_books.all()
        ]  # fmt: skip

    def _decks(self, shelf) -> list[dict]:
        """Decks of cards, each with how many of which cards are in it."""
        if not decks.has_decks(shelf):
            return []
        found = list(shelf.decks.select_related("owner", "place").order_by("pk"))
        if self.mine:
            found = [deck for deck in found if deck.owner_id == self.user.pk]
        self.places.tell(*found)
        told = []
        for deck in found:
            deck.collection = shelf
            cards = sorted(decks.cards_of(deck), key=lambda row: (row.added_at, row.pk))
            place = {}
            if deck.where:
                place = {"place": [step.name for step in deck.where.trail], "place_id": deck.where.pk}
                self.places_used.add(deck.where.pk)
            told.append(
                _filled(
                    name=deck.name, owner=str(deck.owner), game=deck.game, type=deck.format,
                    type_name=deck.format_name, style=deck.style, colors=deck.colors, note=deck.note,
                    made_at=deck.created_at,
                ) | place | {
                    "cards": [
                        {"id": row.item_id, "count": row.count, "part": row.board, "added_at": _plain(row.added_at)}
                        for row in cards if row.item_id in self.told
                    ]
                }
            )  # fmt: skip
        return told

    def _collection(self, shelf) -> dict:
        self.fields = details.fields_of(shelf)
        items = shelf.items.all()
        if self.let_go:  # what is in the bin never is in an export
            items = shelf.items(manager="everything").filter(binned_at=None)
            items = items.filter(Q(gone="") | private.known_to(self.user, [shelf]))
        if self.mine:
            items = items.filter(private.belonging_to(self.user))
        items = items.select_related("owner", "added_by", "box", "keywords").prefetch_related(
            "pictures__added_by", "changes__by", "attachments__file", "tags"
        )
        if shelf.type.additions:
            items = items.select_related("addition_list").prefetch_related("belongs_with__base")
        items = items.prefetch_related(
            Prefetch("personal", Personal.objects.filter(user=self.user), to_attr="yours")  # never someone else's
        ).prefetch_related(Prefetch("loans", Loan.objects.select_related("borrower")))
        items = list(items)
        for item in items:
            item.collection = shelf
        self.places.tell(*items)
        private.withhold(self.user, *items)
        values.tell(self.user, *items)
        withheld = [item for item in items if item.withheld]
        if items and len(withheld) == len(items):
            self.fields = [field for field in self.fields if not field.private]
        left_out = [_name(field.path) for field in details.fields_of(shelf) if field.private] if withheld else []
        kind = linked.kind_of(shelf.type.lookup)
        mine = shelf.owner_id == self.user.pk
        columns = {f"details.{spec['key']}" for spec in shelf.fields if spec.get("column")}
        self.told |= {item.pk for item in items}
        return {
            "@context": kind.context,
            "@type": "schema:Collection",
            "name": shelf.name,
            "type": self._type(shelf.type),
            "owner": str(shelf.owner),
            "belongs_to_everyone": shelf.joint,
            "wall": shelf.wall,
            **_filled(view=shelf.view, sections=shelf.sections),
            "made_at": _plain(shelf.created_at),
            **(_shared(shelf) if mine else {}),
            **_filled(left_out=left_out, series=self._series(shelf, items)),
            **_filled(slot_books=self._slot_books(shelf), decks=self._decks(shelf)),
            "fields": [
                {
                    "name": _name(field.path), "label": field.label, "kind": field.kind,
                    **_filled(options=list(field.options), unit=field.unit),
                    **({"added_by_owner": True} if field.part == "own" else {}),
                    **({"private": True} if field.private else {}),
                    **({"column": True} if _name(field.path) in columns else {}),
                }
                for field in [*self.fields, details.PLACE]
            ],
            "items": [{"@type": kind.types, **self._item(item)} for item in items],
        }  # fmt: skip

    def _item(self, item) -> dict:
        values = {field.path: details.read(item, field.path) for field in self.fields}
        found = {"id": item.pk, **_filled(**{path: v for path, v in values.items() if "data." not in path})}
        found["owner"] = _person(item.belongs_to) or None  # nobody's in particular: everyone's
        if own := _filled(**{path[5:]: v for path, v in values.items() if path.startswith("data.")}):
            found["details"] = own
        if item.box:
            found["box"] = {"id": item.box_id, "title": item.box.title}
        if item.collection.type.additions:
            found |= self._goes_with(item)
        if item.gone:
            found["gone"] = _filled(how=item.gone, on=item.gone_on, to=item.gone_to, got=item.gone_for)
        if item.where:
            found["place"] = [place.name for place in item.where.trail]
            found["place_id"] = item.where.pk
            self.places_used.add(item.where.pk)
        if price := item.market:
            found["market_price"] = _filled(
                each=price.amount, currency=price.currency, source=lookup.source_name(price.source),
                about=price.about, url=price.url, found_at=price.found_at,
            )  # fmt: skip
        yours = self._yours(item, item.yours[0]) if item.yours else {}
        yours |= _filled(lists=[found.name for found in self.lists.get(item.pk, ())])
        yours |= _filled(numbers=self.numbers.get(item.pk))
        if yours or item.yours:
            found["yours"] = yours
        if private.knows(item, self.user) and (loans := [self._loan(loan) for loan in item.loans.all()]):
            found["loans"] = loans
        if private.knows(item, self.user) and (tagged := [self._tag(tag) for tag in item.tags.all()]):
            found["tags"] = tagged
        found |= _filled(added_at=item.added_at, added_by=_person(item.added_by), changed_at=item.changed_at)
        can_change = item.can_change(self.user)
        if item.source:
            found["source"] = _filled(
                key=item.source, name=lookup.source_name(item.source), id=item.source_id, url=item.source_url
            )
        if can_change and (says := self._source_says(item)):
            found["source"] = found.get("source", {}) | says
        if pictures := [self._picture(item, number, one) for number, one in enumerate(item.pictures.all(), 1)]:
            found["pictures"] = pictures
        if spine := self._spine(item):
            found["spine"] = spine
        if seen := getattr(item, "keywords", None):
            found |= _filled(keywords=_filled(seen=list(seen.listed), taken_away=seen.dropped))
        if papers := [self._paper(item, one) for one in item.attachments.all() if one.shared or not item.withheld]:
            found["files"] = papers
        if can_change:  # it can name something that only they may know of
            found |= _filled(same_as=item.same_as)
        if can_change and (history := self._history(item)):
            found["history"] = history
        return found

    def _goes_with(self, item) -> dict:
        """What it is an expansion of, and what someone said about what goes with it. What a source lists, it can say
        again."""
        can_change, rows = item.can_change(self.user), []
        for row in item.belongs_with.all():
            seen = row.base is not None and row.base.collection_id in self.seen
            # Anyone else isn't told of something that they can't see here either.
            if not (seen and not row.apart or can_change and (seen or row.base is None)):
                continue
            told = _filled(title=row.title, id=row.base_id, source=row.source, source_id=row.source_id)
            rows.append(told | ({"apart": True} if row.apart else {}))
        said = getattr(item, "addition_list", None) if can_change else None
        told = _filled(left_out=said.left_out) | ({"off": True} if said.off else {}) if said else {}
        return _filled(goes_with=rows, additions=told)

    @staticmethod
    def _tag(tag) -> dict:
        return _filled(code=tag.code, added_at=tag.added_at)

    @staticmethod
    def _loan(loan) -> dict:
        return _filled(
            to=loan.who, copies=loan.copies if loan.copies > 1 else None, lent_on=loan.lent_on, due_on=loan.due_on,
            returned_on=loan.returned_on, note=loan.note,
        )  # fmt: skip

    def _yours(self, item, personal) -> dict:
        personal.item = item
        return _filled(
            status=personal.status, status_name=str(personal.status_name),
            rating=personal.rating, review=personal.review,
            times=personal.times or None, reads=personal.reads, pages_read=personal.pages_read,
            seconds_heard=personal.seconds_heard, last=personal.last_read,
        )  # fmt: skip

    def _source_says(self, item) -> dict:
        known = {field.path for field in self.fields if field.described}
        if not item.source:  # nobody else has said anything yet, and this keeps a later lookup off
            return {"changed_here": [_name(path) for path in item.edited if path in known | {"cover"}]}
        return _filled(
            checked_at=item.checked_at,
            says={_name(path): value for path, value in item.synced.items() if path in known | {"cover"}},
            changed_here=[_name(path) for path in item.edited if path in known | {"cover"}],
        )

    def _picture(self, item, number: int, picture) -> dict:
        found = _filled(
            id=picture.name.removesuffix(".jpg"), caption=picture.caption, source_url=picture.source_url,
            width=picture.width, height=picture.height, added_at=picture.added_at, added_by=_person(picture.added_by),
            cut=picture.cut,
        )  # fmt: skip
        if picture.name == item.cover:
            found["cover"] = True
        stored = covers.path(picture.name)
        if self.pictures and default_storage.exists(stored):
            name = "-".join(filter(None, [slugify(item.title)[:60], str(item.pk), str(number)]))
            found["file"] = f"pictures/{name}.jpg"
            self.files[found["file"]] = stored
        return found

    def _spine(self, item) -> dict:
        """Its picture, and whether someone chose it. Without a picture, they chose to have none."""
        found = {"own": True} if item.spine_own else {}
        if item.spine:
            found = {"own": item.spine_own}
            if self.pictures and default_storage.exists(stored := covers.path(item.spine)):
                found["file"] = f"pictures/{slugify(item.title)[:60] or 'thing'}-{item.pk}-spine.jpg"
                self.files[found["file"]] = stored
            else:
                found["left_out"] = True
        return found

    def _paper(self, item, one) -> dict:
        found = {"what": one.what, "name": one.title, "size": one.file.size, "shared": one.shared}
        found |= _filled(added_at=one.added_at)
        stored = keeping.path(one.file.name)
        if self.papers and default_storage.exists(stored):
            found["file"] = f"files/{slugify(item.title)[:60] or 'thing'}-{item.pk}-{one.pk}.{one.file.kind}"
            self.files[found["file"]] = stored
        return found

    def _history(self, item) -> list[dict]:
        # Someone else's own fields don't show after a thing has moved, so they aren't in here either.
        known = {field.path for field in self.fields if field.described}
        pictures = {picture.name for picture in item.pictures.all()}
        hidden = {}
        if any(field.private and field.described for field in self.fields):
            hidden = undoing.hidden(self.user, item, item.changes.all(), self.seen)
        found = []
        for change in item.changes.all():
            left_out = hidden.get(change.pk, ())
            values = {path: pair for path, pair in change.values.items() if path in known and path not in left_out}
            if "cover" in change.values:
                pair = [name.removesuffix(".jpg") if name in pictures else None for name in change.values["cover"]]
                values |= {"cover": pair} if any(pair) else {}
            if values:
                found.append(
                    _filled(
                        at=change.at,
                        by=_person(change.by),
                        source=lookup.source_name(change.source),
                        source_key=change.source,
                    )  # fmt: skip
                    | {"changes": {_name(path): {"was": was, "now": now} for path, (was, now) in values.items()}}
                )
        return found
