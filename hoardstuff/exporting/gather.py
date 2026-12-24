"""What an export holds: all that one person can see of some collections, and nothing else.

What someone paid, their notes and the like are only for its owner and the collection's managers: see
inventory/private.py. Someone can also take only their own things, from every collection they are in.

Places come from Places, for whoever asks. History and what a source says are for those who may change the
thing, as on its page."""

from datetime import date, datetime
from decimal import Decimal

from django.core.files.storage import default_storage
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.text import slugify

from hoardstuff import BUILD, lookup, siteconfig
from hoardstuff.files import keeping
from hoardstuff.inventory import covers, details, places, private, values
from hoardstuff.inventory.models import Collection
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import by_item
from hoardstuff.tracking.models import Personal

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


def _person(user) -> str:
    return str(user) if user else ""


class Export:
    """The *document* to write, and the *files* that go beside it, by name: where each picture or file is stored."""

    def __init__(self, user, shelves: list[Collection], *, pictures: bool = False, papers: bool = False,
                 mine: bool = False, let_go: bool = False):  # fmt: skip
        self.user, self.shelves, self.pictures, self.papers = user, shelves, pictures, papers
        self.mine, self.let_go = mine, let_go
        self.places, self.lists = places.Places(user), by_item(user)
        self.files: dict[str, str] = {}
        self.document = {
            "@context": linked.CONTEXT,
            "format": "hoardstuff-export",
            "format_version": FORMAT,
            "made_by": f"HoardStuff {BUILD}",
            "made_at": _plain(timezone.now()),
            "currency": siteconfig.get("currency"),
            "collections": [found for shelf in shelves if (found := self._collection(shelf))["items"] or not mine],
        }

    def _collection(self, shelf) -> dict:
        self.fields = details.fields_of(shelf)
        items = shelf.items.all()
        if self.let_go:  # what is in the bin never is in an export
            items = shelf.items(manager="everything").filter(binned_at=None)
            items = items.filter(Q(gone="") | private.known_to(self.user, [shelf]))
        if self.mine:
            items = items.filter(private.belonging_to(self.user))
        items = items.select_related("owner", "added_by", "box").prefetch_related(
            "pictures__added_by", "changes__by", "attachments__file"
        )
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
        shares = [
            {"with": str(share.group or share.user), "kind": "group" if share.group else "person", "role": share.role}
            for share in shelf.memberships.all()
        ]
        return {
            "@context": kind.context,
            "@type": "schema:Collection",
            "name": shelf.name,
            "type": _filled(
                key=shelf.type.slug, name=shelf.type.name, noun=shelf.type.noun, maker=shelf.type.maker_label,
                lookup=shelf.type.lookup,
            ),
            "owner": str(shelf.owner),
            "belongs_to_everyone": shelf.joint,
            "wall": shelf.wall,
            "made_at": _plain(shelf.created_at),
            **({"shared": shares} if mine and shares else {}),
            **_filled(left_out=left_out),
            "fields": [
                {
                    "name": _name(field.path), "label": field.label, "kind": field.kind,
                    **_filled(options=list(field.options), unit=field.unit),
                    **({"added_by_owner": True} if field.part == "own" else {}),
                    **({"private": True} if field.private else {}),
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
        if item.gone:
            found["gone"] = _filled(how=item.gone, on=item.gone_on, to=item.gone_to, got=item.gone_for)
        if item.where:
            found["place"] = [place.name for place in item.where.trail]
        if price := item.market:
            found["market_price"] = _filled(
                each=price.amount, currency=price.currency, source=lookup.source_name(price.source),
                about=price.about, url=price.url, asked_at=price.asked_at,
            )  # fmt: skip
        yours = self._yours(item, item.yours[0]) if item.yours else {}
        yours |= _filled(lists=[found.name for found in self.lists.get(item.pk, ())])
        if yours or item.yours:
            found["yours"] = yours
        if private.knows(item, self.user) and (loans := [self._loan(loan) for loan in item.loans.all()]):
            found["loans"] = loans
        found |= _filled(added_at=item.added_at, added_by=_person(item.added_by), changed_at=item.changed_at)
        can_change = item.can_change(self.user)
        if item.source:
            found["source"] = _filled(
                key=item.source, name=lookup.source_name(item.source), id=item.source_id, url=item.source_url
            )
            if can_change:
                found["source"] |= self._source_says(item)
        if pictures := [self._picture(item, number, one) for number, one in enumerate(item.pictures.all(), 1)]:
            found["pictures"] = pictures
        if self.pictures and item.spine and default_storage.exists(stored := covers.path(item.spine)):
            name = f"pictures/{slugify(item.title)[:60] or 'thing'}-{item.pk}-spine.jpg"
            found["spine"] = {"file": name}
            self.files[name] = stored
        if papers := [self._paper(item, one) for one in item.attachments.all() if one.shared or not item.withheld]:
            found["files"] = papers
        if can_change:  # it can name something that only they may know of
            found |= _filled(same_as=item.same_as)
        if can_change and (history := self._history(item)):
            found["history"] = history
        return found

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
        return _filled(
            checked_at=item.checked_at,
            says={_name(path): value for path, value in item.synced.items() if path in known},
            changed_here=[_name(path) for path in item.edited if path in known | {"cover"}],
        )

    def _picture(self, item, number: int, picture) -> dict:
        found = _filled(
            id=picture.name.removesuffix(".jpg"), caption=picture.caption, source_url=picture.source_url,
            width=picture.width, height=picture.height, added_at=picture.added_at, added_by=_person(picture.added_by),
        )  # fmt: skip
        if picture.name == item.cover:
            found["cover"] = True
        stored = covers.path(picture.name)
        if self.pictures and default_storage.exists(stored):
            name = "-".join(filter(None, [slugify(item.title)[:60], str(item.pk), str(number)]))
            found["file"] = f"pictures/{name}.jpg"
            self.files[found["file"]] = stored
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
        found = []
        for change in item.changes.all():
            values = {path: pair for path, pair in change.values.items() if path in known}
            if "cover" in change.values:
                pair = [name.removesuffix(".jpg") if name in pictures else None for name in change.values["cover"]]
                values |= {"cover": pair} if any(pair) else {}
            if values:
                found.append(
                    _filled(at=change.at, by=_person(change.by), source=lookup.source_name(change.source))
                    | {"changes": {_name(path): {"was": was, "now": now} for path, (was, now) in values.items()}}
                )
        return found
